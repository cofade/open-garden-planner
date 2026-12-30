"""Main application window."""

import contextlib
import logging
from collections.abc import Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any
from uuid import UUID

from PyQt6.QtCore import QCoreApplication, QEvent, QPoint, Qt, QTimer
from PyQt6.QtGui import QAction, QCloseEvent, QKeySequence, QResizeEvent
from PyQt6.QtWidgets import (
    QApplication,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QSplitter,
    QTabWidget,
    QToolBar,
    QVBoxLayout,
    QWidget,
)

from open_garden_planner.app.agent_host import AgentHost
from open_garden_planner.app.paths import default_dialog_dir, default_save_path
from open_garden_planner.core import (
    ProjectManager,
    calculate_area_and_perimeter,
)
from open_garden_planner.core.georeference import GeoreferenceError, scene_to_gps
from open_garden_planner.core.i18n import (
    format_decimal,
    format_lat_lon,
    format_trimmed,
    list_separator,
)
from open_garden_planner.core.measurement_display import area_text, length_text
from open_garden_planner.core.operations import OperationRefused
from open_garden_planner.core.plan_time import plan_now, plan_timezone
from open_garden_planner.core.plant_renderer import is_plant_type
from open_garden_planner.core.solar import plan_place
from open_garden_planner.core.tools import ToolType
from open_garden_planner.core.unit_preference import get_unit_preference
from open_garden_planner.core.units import LengthStyle
from open_garden_planner.services.companion_planting_service import (
    ANTAGONISTIC,
    BENEFICIAL,
    CompanionPlantingService,
)
from open_garden_planner.services.export_service import ExportService
from open_garden_planner.services.soil_service import (
    ALL_PARAMS,
    PARAM_K,
    PARAM_N,
    PARAM_OVERALL,
    PARAM_P,
    PARAM_PH,
    SoilService,
)
from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
from open_garden_planner.ui.canvas.canvas_view import CanvasView
from open_garden_planner.ui.icons import get_icon, get_pixmap
from open_garden_planner.ui.operations.binding import bind_action, bind_signal, declare_key
from open_garden_planner.ui.panels import (
    CompanionPanel,
    ConstraintsPanel,
    CropRotationPanel,
    JournalPanel,
    LayersPanel,
    PestOverviewPanel,
    PlantDatabasePanel,
    PlantListsPanel,
    PlantSearchPanel,
    PropertiesPanel,
)
from open_garden_planner.ui.sun_export_gate import ExportCanceled
from open_garden_planner.ui.theme import (
    ThemeMode,
    set_text_role,
    theme_color,
)
from open_garden_planner.ui.units_notifier import units_notifier
from open_garden_planner.ui.views.harvest_view import HarvestView
from open_garden_planner.ui.views.planting_calendar_view import PlantingCalendarView
from open_garden_planner.ui.views.seed_inventory_view import SeedInventoryView
from open_garden_planner.ui.views.tasks_view import TasksView
from open_garden_planner.ui.widgets import (
    CategoryToolbar,
    CollapsiblePanel,
    ConstraintToolbar,
    MainToolbar,
    SidebarController,
    TaskReminderBar,
    UpdateBar,
)
from open_garden_planner.ui.widgets.soil_overlay_legend import SoilOverlayLegend
from open_garden_planner.ui.widgets.toolbar_rows import ToolbarRows

if TYPE_CHECKING:
    import datetime

    from open_garden_planner.agent_api import AgentApiServer
    from open_garden_planner.app.assistant_host import AssistantHost
    from open_garden_planner.core.sim_clock import SimChange
    from open_garden_planner.services.update_checker import ReleaseInfo
    from open_garden_planner.ui.view3d.workspace_capture import WorkspaceCaptureCoordinator

logger = logging.getLogger(__name__)

#: The sidebar's default width. NOT a share of the window (#796 asked, because
#: 450 px is 35 % of a 1280 px window): the Properties form has no horizontal
#: scroll bar and its German rows need 388 to 406 px, so anything narrower cuts
#: them at the right edge (tests/integration/test_chrome_layout.py).
_SIDEBAR_DEFAULT_WIDTH = 450










def _is_blank_soil_add(record: Any) -> bool:
    """True when an add form has no readings, notes or texture (ignoring date and mode).

    Covers an untouched OK on a new soil-test form after a lab record, after a kit
    record, or after a leaked hybrid kit record (#1190). A notes-only add is not
    blank, and neither is a selected soil texture: the amendment engine reads the
    texture, so a texture-only Kit entry is stored and a texture-only Lab entry
    reaches the "enter at least one laboratory reading" warning.
    """
    from open_garden_planner.models.soil_test import LAB_PPM_KEYS

    if (
        record is None
        or record.ph is not None
        or record.notes
        or record.soil_texture is not None
    ):
        return False
    level_fields = ("n_level", "p_level", "k_level", "ca_level", "mg_level", "s_level")
    return all(getattr(record, field, None) is None for field in (*level_fields, *LAB_PPM_KEYS))


def _records_equivalent(a: object, b: object) -> bool:
    """True iff two SoilTestRecord instances match field-by-field, ignoring only id.

    Used by ``_open_soil_test_dialog`` (F12 / F2.6c) to skip ``AddSoilTestCommand``
    when the form exactly repeats the current sample. The date and the soil texture
    are part of a sample's identity: the same readings on another date (or with a
    different texture) are a deliberate second entry, not a duplicate, so they must
    not be ignored (#1190 review).
    """
    if a is None or b is None:
        return False
    fields = (
        "ph",
        "n_level", "p_level", "k_level",
        "ca_level", "mg_level", "s_level",
        "n_ppm", "p_ppm", "k_ppm",
        "ca_ppm", "mg_ppm", "s_ppm",
        "notes",
        "date",
        "mode",
        "soil_texture",
    )
    return all(getattr(a, f, None) == getattr(b, f, None) for f in fields)


def _should_skip_add_after_dialog(
    form_record: object,
    latest_after_dialog: object,
) -> bool:
    """Decide whether to skip ``AddSoilTestCommand`` after the soil test dialog closes.

    Compare the form against the LIVE latest record only. The record the dialog opened
    on may have been deleted or replaced while it was open, so that opening snapshot
    must not veto a valid add (#1190 review). An untouched blank form is handled by
    ``_is_blank_soil_add`` by the caller; this guard only suppresses an exact repeat of
    the sample that is current now (same date, texture and readings).
    """
    return latest_after_dialog is not None and _records_equivalent(
        form_record, latest_after_dialog
    )




class GardenPlannerApp(QMainWindow):
    """Main application window for Open Garden Planner.

    Provides the main window with menu bar, status bar, and central widget area.
    """

    def __init__(self) -> None:
        """Initialize the main window."""
        super().__init__()
        # Run the one-time library migration before any store resolves its folder (#767).
        self._library_migration_outcome = self._migrate_library_at_startup()
        self._library_migration_notice: QMessageBox | None = None
        self._apply_unit_setting()
        self._last_cursor_cm = (0.0, 0.0)
        self._agent_frost_alerts: list[Any] = []
        self._agent_notice_text = ""   # #736: the agent's "preparing" status-bar line
        self._agent_host = AgentHost(self)

        # Ensure main window inherits application icon directly for Win32 taskbar
        app = QApplication.instance()
        if app is not None and not app.windowIcon().isNull():
            self.setWindowIcon(app.windowIcon())
        from open_garden_planner.app.win32_taskbar import setup_windows_taskbar_icon
        setup_windows_taskbar_icon(self)

        self.setMinimumSize(800, 600)

        # Persistent UI state (window geometry, main splitter)
        from open_garden_planner.app.ui_state import UiStateStore
        self._ui_state = UiStateStore()

        # Project manager for save/load
        self._project_manager = ProjectManager(self)
        self._project_manager.project_changed.connect(self._update_window_title)
        self._project_manager.dirty_changed.connect(self._update_window_title)
        self._project_manager.location_changed.connect(self._on_location_changed)
        from open_garden_planner.core.plant_regions import region_of
        from open_garden_planner.ui.plant_region_state import plant_region_state

        plant_region_state.set_plan_region(region_of(self._project_manager.location))
        self._project_manager.crop_rotation_changed.connect(self._on_crop_rotation_changed)
        self._project_manager.season_changed.connect(self._on_season_changed)

        # The view controls (#824): toggles, tabs and menu ticks in one place; it holds
        # only this window and reads each widget when it is used.
        from open_garden_planner.app.view_controls import ViewControls

        self._view_controls = ViewControls(self)

        # Set up UI components
        self._setup_menu_bar()
        self._setup_status_bar()
        self._setup_central_widget()
        self._restore_ui_state()

        # Set up auto-save manager
        self._setup_autosave()

        # Preview mode state
        self._preview_mode = False
        #: True while a document boundary is rewiring the plan (#945): a plan
        #: zone change is then stored silently, because a clock listener may
        #: raise and a load must finish opening the document first.
        self._document_loading = False
        self._pre_preview_state: dict | None = None
        self._active_satellite_picker: QWidget | None = None
        self._app_close_pending = False

        # Initial window title
        self._update_window_title()

        # First-launch fallback: maximize. On subsequent launches the persisted
        # geometry from _restore_ui_state() above is honoured instead.
        if not self._geometry_restored:
            self.showMaximized()
            self._sun_toolbar.reflow()
            if (layout := self.layout()) is not None:
                layout.activate()
        # Deferred initial fit; member timer so closeEvent or an explicit zoom
        # cancels it before it can overwrite the viewport (#1206, PF-TST-14/41).
        self._initial_fit_timer = QTimer(self)
        self._initial_fit_timer.setSingleShot(True)
        self._initial_fit_timer.timeout.connect(self.canvas_view.fit_in_view)
        self._initial_fit_timer.start(100)

        # Check for recovery files after UI is fully loaded
        # Then show welcome dialog if enabled
        QTimer.singleShot(500, self._startup_sequence)

        # Check for updates in background (2-second delay so UI is fully ready)
        QTimer.singleShot(2000, self._start_update_check)

        # Agent API (US-D1.1): bridge + opt-in embedded MCP server.
        self._setup_agent_api()

        # Garden Assistant (ADR-092, #1283): lazy worker facade; no PydanticAI
        # import or worker thread until the first turn is sent.
        from open_garden_planner.app.assistant_host import AssistantHost
        from open_garden_planner.ui.assistant.dock import AssistantDock

        self._assistant_host = AssistantHost(self, writes_enabled=False)
        self.assistant_dock = AssistantDock(self._assistant_host, self._agent_host.op_context, self)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.assistant_dock)
        self.assistant_dock.hide()
        self.assistant_dock.open_settings.connect(lambda: self._on_preferences(assistant=True))
        self.assistant_dock.visibilityChanged.connect(self._assistant_action.setChecked)

    def _migrate_library_at_startup(self) -> Any:
        """Copy the legacy user library into Documents once, before stores are built.

        On failure the session keeps using the old folder (``library_migration`` set the
        fallback); one clear non-modal notice is shown after the window appears, and the
        next start retries because no completion marker was written (#767).
        """
        from open_garden_planner.services.library_migration import ensure_library_ready

        outcome = ensure_library_ready()
        if outcome.status == "failed":
            logger.error(
                "Library migration failed (%s); using %s for this session",
                outcome.error, outcome.legacy_dir,
            )

            def _show() -> None:
                with contextlib.suppress(RuntimeError):
                    self._show_library_migration_notice(outcome)

            QTimer.singleShot(0, _show)
        return outcome

    def _show_library_migration_notice(self, outcome: Any) -> None:
        """One clear non-modal message when the library could not be moved to Documents."""
        try:
            text = self.tr(
                "Open Garden Planner could not move your library to Documents.\n\n"
                "Your existing library is still in use for this session. The app will try "
                "again the next time it starts.\n\nDetails: {error}"
            ).format(error=outcome.error or self.tr("write access was refused"))
            box = QMessageBox(
                QMessageBox.Icon.Warning,
                self.tr("Library folder not available"),
                text,
                QMessageBox.StandardButton.Ok,
                self,
            )
            box.setModal(False)
            box.setWindowModality(Qt.WindowModality.NonModal)
            box.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
            box.show()
            self._library_migration_notice = box
        except RuntimeError:
            pass

    def _setup_agent_api(self) -> None:
        """Create the main-thread bridge and defer auto-start if the user enabled it."""
        from open_garden_planner.agent_api import MainThreadBridge

        self._agent_bridge = MainThreadBridge(self)
        self._agent_server: AgentApiServer | None = None
        # Auto-start shortly after launch (when enabled in Preferences).
        QTimer.singleShot(1500, self._maybe_start_agent_api)

    @property
    def assistant_host(self) -> "AssistantHost":
        """The lazy Garden Assistant host facade (ADR-092, #1283)."""
        return self._assistant_host

    def _on_frost_alerts_ready(self, alerts: list[Any]) -> None:
        """Keep the app's copy of the calendar's frost alerts (US-D3.3).

        The task operations read it (``OpContext.frost_alerts``), so an agent's task
        list carries the same frost entries as the Tasks view.
        """
        self._agent_frost_alerts = list(alerts or [])

    def _maybe_start_agent_api(self) -> None:
        return self._agent_host._maybe_start_agent_api()

    def _start_agent_api(self) -> None:
        return self._agent_host._start_agent_api()

    def _stop_agent_api(self) -> None:
        return self._agent_host._stop_agent_api()

    def _set_action_icon(self, action: QAction, icon_name: str) -> None:
        """Assign a themed menu icon and track it for theme-switch refresh."""
        icon = get_icon(icon_name)
        if icon is not None:
            action.setIcon(icon)
        self._icon_actions.append((action, icon_name))

    def _make_icon_label(self, icon_name: str, size: int = 14, tooltip: str = "") -> QLabel:
        """A pixmap-only QLabel for chrome that has no ``setIcon`` (status bar
        segments), tracked for theme-switch refresh (#310)."""
        label = QLabel()
        label.setFixedSize(size + 2, size + 2)
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        if tooltip:
            label.setToolTip(tooltip)
        pixmap = get_pixmap(icon_name, size)
        if pixmap is not None:
            label.setPixmap(pixmap)
        self._icon_labels.append((label, icon_name, size))
        return label

    def _set_tab_icon(self, widget: QWidget, icon_name: str) -> None:
        """Themed dashboard-tab icon, tracked for theme-switch refresh (#310)."""
        index = self._tab_widget.indexOf(widget)
        icon = get_icon(icon_name)
        if index >= 0 and icon is not None:
            self._tab_widget.setTabIcon(index, icon)
        self._tab_icons.append((widget, icon_name))

    def eventFilter(self, obj: Any, event: QEvent) -> bool:
        """The status-bar sun icon follows the transient sun hint's visibility
        (the hint is shown/hidden from the sun-sim controller; #310)."""
        if obj is getattr(self, "_sun_hint_label", None) and event.type() in (
            QEvent.Type.Show, QEvent.Type.Hide, QEvent.Type.ShowToParent, QEvent.Type.HideToParent
        ):
            self._sun_hint_icon.setVisible(not self._sun_hint_label.isHidden())
        return super().eventFilter(obj, event)

    def refresh_theme_icons(self) -> None:
        """Replay every tracked chrome icon after a theme switch (§8.21):
        menu actions, status-bar pixmap labels, dashboard tab icons and the
        frost badge (#310).

        getattr fallback: safe even if a future call ordering themes the
        window before _setup_menu_bar has created the tracking lists.
        """
        for action, icon_name in getattr(self, "_icon_actions", []):
            icon = get_icon(icon_name)
            if icon is not None:
                action.setIcon(icon)
        for label, icon_name, size in getattr(self, "_icon_labels", []):
            pixmap = get_pixmap(icon_name, size)
            if pixmap is not None:
                label.setPixmap(pixmap)
        tab_widget = getattr(self, "_tab_widget", None)
        if tab_widget is not None:
            for widget, icon_name in getattr(self, "_tab_icons", []):
                index = tab_widget.indexOf(widget)
                icon = get_icon(icon_name)
                if index >= 0 and icon is not None:
                    tab_widget.setTabIcon(index, icon)
        if getattr(self, "_frost_badge_state", None) is not None:
            self._on_frost_alert_ready(*self._frost_badge_state)

    def _setup_menu_bar(self) -> None:
        """Set up the menu bar with File, Edit, View, Help menus."""
        menubar = self.menuBar()
        self._icon_actions: list[tuple[QAction, str]] = []
        self._icon_labels: list[tuple[QLabel, str, int]] = []
        self._tab_icons: list[tuple[QWidget, str]] = []
        self._frost_badge_state: tuple[int, str] | None = None

        # File menu
        file_menu = menubar.addMenu(self.tr("&File"))
        self._setup_file_menu(file_menu)

        # Edit menu
        edit_menu = menubar.addMenu(self.tr("&Edit"))
        self._setup_edit_menu(edit_menu)

        # View menu
        view_menu = menubar.addMenu(self.tr("&View"))
        self._setup_view_menu(view_menu)

        # Plants menu
        plants_menu = menubar.addMenu(self.tr("&Plants"))
        self._setup_plants_menu(plants_menu)

        # Garden menu (US-12.10a — soil tests; expanded in 12.10b–e)
        garden_menu = menubar.addMenu(self.tr("&Garden"))
        self._setup_garden_menu(garden_menu)

        # Help menu
        help_menu = menubar.addMenu(self.tr("&Help"))
        self._setup_help_menu(help_menu)

    def _setup_file_menu(self, menu: QMenu) -> None:
        """Set up the File menu actions."""
        # New Project
        new_action = bind_action(
            self.tr("&New Project"), op="new_plan", parent=self,
            shortcut=QKeySequence("Ctrl+N"), triggered=self._on_new_project,
        )
        new_action.setStatusTip(self.tr("Create a new garden project"))
        self._set_action_icon(new_action, "file_new")
        menu.addAction(new_action)

        example_action = bind_action(
            self.tr("New from example..."), op="new_plan_from_template", parent=self,
            triggered=self._on_new_from_example,
        )
        self._set_action_icon(example_action, "file_new")
        menu.addAction(example_action)
        template_action = bind_action(
            self.tr("New from template..."), op="new_plan_from_template", parent=self,
            triggered=self._on_new_from_template,
        )
        self._set_action_icon(template_action, "file_open")
        menu.addAction(template_action)

        # Open Project
        open_action = bind_action(
            self.tr("&Open..."), op="open_plan", parent=self,
            shortcut=QKeySequence("Ctrl+O"), triggered=self._on_open_project,
        )
        open_action.setStatusTip(self.tr("Open an existing project"))
        self._set_action_icon(open_action, "file_open")
        menu.addAction(open_action)

        # Open Recent submenu
        self._recent_menu = menu.addMenu(self.tr("Open &Recent"))
        self._set_action_icon(self._recent_menu.menuAction(), "recent")
        self._recent_menu.aboutToShow.connect(self._populate_recent_menu)

        menu.addSeparator()

        # Save
        save_action = bind_action(
            self.tr("&Save"), op="save_plan", parent=self,
            shortcut=QKeySequence("Ctrl+S"), triggered=self._on_save,
        )
        save_action.setStatusTip(self.tr("Save the current project"))
        self._set_action_icon(save_action, "file_save")
        menu.addAction(save_action)

        # Save As
        save_as_action = bind_action(
            self.tr("Save &As..."), op="save_plan", parent=self,
            shortcut=QKeySequence("Ctrl+Shift+S"), triggered=self._on_save_as,
        )
        save_as_action.setStatusTip(self.tr("Save the project with a new name"))
        self._set_action_icon(save_as_action, "file_save_as")
        menu.addAction(save_as_action)

        save_template_action = bind_action(
            self.tr("Save as template..."), op="save_plan_as_template", parent=self,
            triggered=self._on_save_template,
        )
        self._set_action_icon(save_template_action, "file_save_as")
        menu.addAction(save_template_action)

        export_library_action = bind_action(
            self.tr("Export library..."), op="export_library", parent=self,
            triggered=self._on_export_library,
        )
        export_library_action.setStatusTip(
            self.tr("Save your plants, seeds, rules, guilds, templates and plant lists in one file")
        )
        self._set_action_icon(export_library_action, "file_export")
        menu.addAction(export_library_action)

        import_library_action = bind_action(
            self.tr("Import library..."), op="import_library", parent=self,
            triggered=self._on_import_library,
        )
        import_library_action.setStatusTip(
            self.tr("Merge a library file exported by Open Garden Planner")
        )
        self._set_action_icon(import_library_action, "file_import")
        menu.addAction(import_library_action)

        menu.addSeparator()

        # Manage Seasons (US-10.7)
        seasons_action = bind_action(
            self.tr("&Manage Seasons..."),
            op="create_season",
            parent=self,
            triggered=self._on_manage_seasons,
        )
        seasons_action.setStatusTip(self.tr("Create a new season or switch between seasons"))
        self._set_action_icon(seasons_action, "seasons")
        menu.addAction(seasons_action)

        menu.addSeparator()

        # Import Background Image
        import_image_action = bind_action(
            self.tr("&Import Background Image..."),
            op="import_background_image",
            parent=self,
            triggered=self._on_import_background_image,
        )
        import_image_action.setStatusTip(self.tr("Import a background image (satellite photo, etc.)"))
        self._set_action_icon(import_image_action, "background_image")
        menu.addAction(import_image_action)

        # Load Satellite Background (via embedded Google Maps picker)
        load_satellite_action = bind_action(
            self.tr("Load Sa&tellite Background..."),
            op="apply_satellite_background",
            parent=self,
            triggered=self._on_load_satellite_background,
        )
        self._load_satellite_action = load_satellite_action
        # QMenu does not show action tooltips by default; enable them so the
        # missing-key guidance is visible without opening the Preferences.
        menu.setToolTipsVisible(True)
        self._set_action_icon(load_satellite_action, "satellite")
        menu.addAction(load_satellite_action)
        self._update_satellite_menu_state()

        # Import DXF
        import_dxf_action = bind_action(
            self.tr("Import &DXF..."), op="import_dxf", parent=self,
            triggered=self._on_import_dxf,
        )
        import_dxf_action.setStatusTip(self.tr("Import a DXF CAD file onto the canvas"))
        self._set_action_icon(import_dxf_action, "file_import")
        menu.addAction(import_dxf_action)

        # Set Garden Location
        location_action = bind_action(
            self.tr("Set Garden &Location..."),
            op="set_garden_location",
            parent=self,
            triggered=self._on_set_location,
        )
        location_action.setStatusTip(self.tr("Set GPS coordinates and frost dates for planting calendar"))
        self._set_action_icon(location_action, "location")
        menu.addAction(location_action)

        # Set North Orientation (#663)
        north_action = bind_action(
            self.tr("Set North Orientation..."),
            op="set_north_orientation",
            parent=self,
            triggered=self._on_set_north_orientation,
        )
        north_action.setStatusTip(
            self.tr("Point true north on the plan without rotating the drawing")
        )
        self._set_action_icon(north_action, "sun_sim")
        menu.addAction(north_action)

        # Set Georeference (#1041): the manual edit dialog; its OK runs the set_georeference
        # operation, one undo step.
        set_georef_action = bind_action(
            self.tr("Set &Georeference..."),
            op="set_georeference",
            parent=self,
            triggered=self._on_set_georeference,
        )
        set_georef_action.setStatusTip(
            self.tr("Say which GPS position a point of the plan lies at, and its scale")
        )
        self._set_action_icon(set_georef_action, "location")
        menu.addAction(set_georef_action)

        # Clear Georeference (#1041): the plan keeps the anchor of a satellite import or an
        # agent's set_georeference until it is cleared here (the clear_georeference
        # operation, one undo step)
        clear_georef_action = bind_action(
            self.tr("Clear Georeference"),
            op="clear_georeference",
            parent=self,
            triggered=self._on_clear_georeference,
        )
        clear_georef_action.setStatusTip(
            self.tr(
                "Remove the plan's georeference (its GPS anchor and calibration); a "
                "satellite background keeps its own centre coordinates. Undo restores it."
            )
        )
        self._set_action_icon(clear_georef_action, "location")
        menu.addAction(clear_georef_action)
        self._clear_georef_action = clear_georef_action
        clear_georef_action.setEnabled(self._project_manager.georeference is not None)
        self._project_manager.georeference_changed.connect(
            lambda georef: clear_georef_action.setEnabled(georef is not None)
        )
        self._project_manager.georeference_changed.connect(
            lambda _georef: self._refresh_geo_readout()
        )

        menu.addSeparator()

        # Export submenu
        export_menu = menu.addMenu(self.tr("&Export"))
        self._set_action_icon(export_menu.menuAction(), "file_export")

        export_png = bind_action(
            self.tr("Export as &PNG..."), op="export_png", parent=self,
            triggered=self._on_export_png,
        )
        export_png.setStatusTip(self.tr("Export the plan as a PNG image"))
        self._set_action_icon(export_png, "export_png")
        export_menu.addAction(export_png)

        export_svg = bind_action(
            self.tr("Export as &SVG..."), op="export_svg", parent=self,
            triggered=self._on_export_svg,
        )
        export_svg.setStatusTip(self.tr("Export the plan as an SVG vector file"))
        self._set_action_icon(export_svg, "export_svg")
        export_menu.addAction(export_svg)

        export_csv = bind_action(
            self.tr("Export Plant List as &CSV..."), op="export_csv", parent=self,
            triggered=self._on_export_plant_csv,
        )
        export_csv.setStatusTip(self.tr("Export all plants to a CSV spreadsheet"))
        self._set_action_icon(export_csv, "export_csv")
        export_menu.addAction(export_csv)

        export_dxf = bind_action(
            self.tr("Export as D&XF..."), op="export_dxf", parent=self,
            triggered=self._on_export_dxf,
        )
        export_dxf.setStatusTip(self.tr("Export the plan as a DXF file for CAD software"))
        self._set_action_icon(export_dxf, "export_dxf")
        export_menu.addAction(export_dxf)

        export_pdf_report = bind_action(
            self.tr("Export PDF &Report..."), op="export_pdf", parent=self,
            triggered=self._on_export_pdf_report,
        )
        export_pdf_report.setStatusTip(self.tr("Generate a multi-page PDF report of the garden plan"))
        self._set_action_icon(export_pdf_report, "export_pdf")
        export_menu.addAction(export_pdf_report)

        menu.addSeparator()

        # Print
        # The preview keeps the options dialog and the page-by-page preview; the paint
        # routine behind it is the one print_plan runs (GardenPrintManager.print_to).
        print_action = bind_action(
            self.tr("&Print..."), op="print_plan", parent=self,
            shortcut=QKeySequence("Ctrl+P"), triggered=self._on_print,
        )
        print_action.setStatusTip(self.tr("Print the garden plan"))
        self._set_action_icon(print_action, "print")
        menu.addAction(print_action)

        menu.addSeparator()

        # Exit
        exit_action = QAction(self.tr("E&xit"), self)
        exit_action.setShortcut(QKeySequence("Alt+F4"))
        exit_action.setStatusTip(self.tr("Exit the application"))
        exit_action.triggered.connect(self.close)
        self._set_action_icon(exit_action, "exit")
        menu.addAction(exit_action)

    def _setup_edit_menu(self, menu: QMenu) -> None:
        """Set up the Edit menu actions."""
        # Undo
        self._undo_action = bind_action(
            self.tr("&Undo"), op="undo", parent=self, triggered=self._on_undo
        )
        self._undo_action.setShortcut(QKeySequence("Ctrl+Z"))
        self._undo_action.setStatusTip(self.tr("Undo the last action"))
        self._undo_action.setEnabled(False)  # Disabled until there's something to undo
        self._set_action_icon(self._undo_action, "undo")
        menu.addAction(self._undo_action)

        # Redo
        self._redo_action = bind_action(
            self.tr("&Redo"), op="redo", parent=self, triggered=self._on_redo
        )
        self._redo_action.setShortcut(QKeySequence("Ctrl+Y"))
        self._redo_action.setStatusTip(self.tr("Redo the last undone action"))
        self._redo_action.setEnabled(False)  # Disabled until there's something to redo
        self._set_action_icon(self._redo_action, "redo")
        menu.addAction(self._redo_action)

        menu.addSeparator()

        # Cut
        cut_action = bind_action(
            self.tr("Cu&t"),
            op="cut_objects",
            shortcut="Ctrl+X",
            parent=self,
            triggered=self._on_cut,
        )
        cut_action.setStatusTip(self.tr("Cut selected objects"))
        self._set_action_icon(cut_action, "cut")
        menu.addAction(cut_action)

        # Copy
        copy_action = bind_action(
            self.tr("&Copy"),
            op="copy_objects",
            shortcut="Ctrl+C",
            parent=self,
            triggered=self._on_copy,
        )
        copy_action.setStatusTip(self.tr("Copy selected objects"))
        self._set_action_icon(copy_action, "copy")
        menu.addAction(copy_action)

        # Paste
        paste_action = bind_action(
            self.tr("&Paste"),
            op="paste_objects",
            shortcut="Ctrl+V",
            parent=self,
            triggered=self._on_paste,
        )
        paste_action.setStatusTip(self.tr("Paste objects from clipboard"))
        self._set_action_icon(paste_action, "paste")
        menu.addAction(paste_action)

        # Duplicate
        duplicate_action = bind_action(
            self.tr("Dupl&icate"),
            op="duplicate_objects",
            shortcut="Ctrl+D",
            parent=self,
            triggered=self._on_duplicate,
        )
        duplicate_action.setStatusTip(self.tr("Duplicate selected objects"))
        self._set_action_icon(duplicate_action, "duplicate")
        menu.addAction(duplicate_action)

        # Delete
        self._delete_action = bind_action(self.tr("&Delete"), op="delete_objects", parent=self)
        self._delete_action.setShortcut(QKeySequence("Delete"))
        self._delete_action.setStatusTip(self.tr("Delete selected objects"))
        self._set_action_icon(self._delete_action, "delete")
        menu.addAction(self._delete_action)

        menu.addSeparator()

        # Select All
        select_all_action = bind_action(
            self.tr("Select &All"),
            view_only="Selects every object; selection is view state.",
            parent=self,
            triggered=self._on_select_all,
        )
        select_all_action.setShortcut(QKeySequence("Ctrl+A"))
        select_all_action.setStatusTip(self.tr("Select all objects"))
        self._set_action_icon(select_all_action, "select_all")
        menu.addAction(select_all_action)

        # Find & Replace
        find_replace_action = bind_action(
            self.tr("&Find && Replace…"),
            view_only=(
                "Shows or hides the Find & Replace window; its own buttons declare their "
                "writes (replace_species) and the search is find_objects."
            ),
            shortcut="Ctrl+H",
            parent=self,
            triggered=self._on_toggle_find_replace,
        )
        find_replace_action.setStatusTip(self.tr("Find and replace objects by name, type, layer or species"))
        self._set_action_icon(find_replace_action, "find_replace")
        self._find_replace_action = find_replace_action
        menu.addAction(find_replace_action)

        menu.addSeparator()

        # Align submenu
        align_menu = menu.addMenu(self.tr("Ali&gn && Distribute"))
        self._set_action_icon(align_menu.menuAction(), "align")

        align_left = bind_action(
            self.tr("Align &Left"), op="align_objects", parent=self,
            triggered=self._on_align_left,
        )
        align_left.setStatusTip(self.tr("Align selected objects to the left edge"))
        self._set_action_icon(align_left, "align_left")
        align_menu.addAction(align_left)

        align_right = bind_action(
            self.tr("Align &Right"), op="align_objects", parent=self,
            triggered=self._on_align_right,
        )
        align_right.setStatusTip(self.tr("Align selected objects to the right edge"))
        self._set_action_icon(align_right, "align_right")
        align_menu.addAction(align_right)

        align_top = bind_action(
            self.tr("Align &Top"), op="align_objects", parent=self,
            triggered=self._on_align_top,
        )
        align_top.setStatusTip(self.tr("Align selected objects to the top edge"))
        self._set_action_icon(align_top, "align_top")
        align_menu.addAction(align_top)

        align_bottom = bind_action(
            self.tr("Align &Bottom"), op="align_objects", parent=self,
            triggered=self._on_align_bottom,
        )
        align_bottom.setStatusTip(self.tr("Align selected objects to the bottom edge"))
        self._set_action_icon(align_bottom, "align_bottom")
        align_menu.addAction(align_bottom)

        align_center_h = bind_action(
            self.tr("Align Center &Horizontally"), op="align_objects", parent=self,
            triggered=self._on_align_center_h,
        )
        align_center_h.setStatusTip(self.tr("Align selected objects to horizontal center"))
        self._set_action_icon(align_center_h, "align_center_h")
        align_menu.addAction(align_center_h)

        align_center_v = bind_action(
            self.tr("Align Center &Vertically"), op="align_objects", parent=self,
            triggered=self._on_align_center_v,
        )
        align_center_v.setStatusTip(self.tr("Align selected objects to vertical center"))
        self._set_action_icon(align_center_v, "align_center_v")
        align_menu.addAction(align_center_v)

        align_menu.addSeparator()

        dist_h = bind_action(
            self.tr("&Distribute Horizontal"), op="distribute_objects", parent=self,
            triggered=self._on_distribute_horizontal,
        )
        dist_h.setStatusTip(self.tr("Distribute selected objects with equal horizontal spacing"))
        self._set_action_icon(dist_h, "distribute_h")
        align_menu.addAction(dist_h)

        dist_v = bind_action(
            self.tr("D&istribute Vertical"), op="distribute_objects", parent=self,
            triggered=self._on_distribute_vertical,
        )
        dist_v.setStatusTip(self.tr("Distribute selected objects with equal vertical spacing"))
        self._set_action_icon(dist_v, "distribute_v")
        align_menu.addAction(dist_v)

        # Arrange submenu (#338) — stacking order within a layer
        arrange_menu = menu.addMenu(self.tr("Arra&nge"))
        self._set_action_icon(arrange_menu.menuAction(), "arrange")

        self._arrange_front_action = bind_action(
            self.tr("Bring to &Front"), op="arrange_objects", parent=self,
            triggered=self._on_arrange_front,
        )
        self._arrange_front_action.setShortcuts(
            [QKeySequence("Ctrl+Shift+]"), QKeySequence("Ctrl+Shift+Up")]
        )
        self._arrange_front_action.setStatusTip(
            self.tr("Bring the selected objects to the front of their layer")
        )
        self._set_action_icon(self._arrange_front_action, "arrange_front")
        arrange_menu.addAction(self._arrange_front_action)

        self._arrange_forward_action = bind_action(
            self.tr("Bring F&orward"), op="arrange_objects", parent=self,
            triggered=self._on_arrange_forward,
        )
        self._arrange_forward_action.setShortcuts(
            [QKeySequence("Ctrl+]"), QKeySequence("Ctrl+Up")]
        )
        self._arrange_forward_action.setStatusTip(
            self.tr("Bring the selected objects one step forward")
        )
        self._set_action_icon(self._arrange_forward_action, "arrange_forward")
        arrange_menu.addAction(self._arrange_forward_action)

        self._arrange_backward_action = bind_action(
            self.tr("Send Back&ward"), op="arrange_objects", parent=self,
            triggered=self._on_arrange_backward,
        )
        self._arrange_backward_action.setShortcuts(
            [QKeySequence("Ctrl+["), QKeySequence("Ctrl+Down")]
        )
        self._arrange_backward_action.setStatusTip(
            self.tr("Send the selected objects one step backward")
        )
        self._set_action_icon(self._arrange_backward_action, "arrange_backward")
        arrange_menu.addAction(self._arrange_backward_action)

        self._arrange_back_action = bind_action(
            self.tr("Send to &Back"), op="arrange_objects", parent=self,
            triggered=self._on_arrange_back,
        )
        self._arrange_back_action.setShortcuts(
            [QKeySequence("Ctrl+Shift+["), QKeySequence("Ctrl+Shift+Down")]
        )
        self._arrange_back_action.setStatusTip(
            self.tr("Send the selected objects to the back of their layer")
        )
        self._set_action_icon(self._arrange_back_action, "arrange_back")
        arrange_menu.addAction(self._arrange_back_action)

        menu.addSeparator()

        # Canvas Size
        canvas_size_action = bind_action(
            self.tr("Canvas Si&ze..."),
            op="set_canvas_size",
            parent=self,
            triggered=self._on_canvas_size,
        )
        canvas_size_action.setStatusTip(self.tr("Resize the canvas dimensions"))
        self._set_action_icon(canvas_size_action, "canvas_size")
        menu.addAction(canvas_size_action)
        self._surroundings_action = bind_action(
            self.tr("Surroundings..."), op="set_surroundings", parent=self,
            triggered=self._on_surroundings,
        )
        self._set_action_icon(self._surroundings_action, "view3d")
        menu.addAction(self._surroundings_action)

        menu.addSeparator()

        # Auto-Save submenu
        autosave_menu = menu.addMenu(self.tr("Auto-&Save"))
        self._set_action_icon(autosave_menu.menuAction(), "autosave")

        # Toggle auto-save
        self._autosave_action = bind_action(
            self.tr("&Enable Auto-Save"),
            op="set_app_setting",
            parent=self,
            triggered=self._on_toggle_autosave,
        )
        self._autosave_action.setCheckable(True)
        self._autosave_action.setStatusTip(self.tr("Enable or disable automatic saving"))
        self._set_action_icon(self._autosave_action, "autosave")
        autosave_menu.addAction(self._autosave_action)

        autosave_menu.addSeparator()

        # Auto-save interval options
        self._autosave_interval_actions: list[QAction] = []
        from open_garden_planner.core.app_settings import AUTOSAVE_INTERVALS

        for minutes in AUTOSAVE_INTERVALS:  # the values an agent may set too (#824)
            label = self.tr("{n} minute(s)").format(n=minutes)
            action = bind_action(
                label,
                op="set_app_setting",
                parent=self,
                triggered=lambda _checked, m=minutes: self._on_set_autosave_interval(m),
            )
            action.setCheckable(True)
            action.setData(minutes)
            autosave_menu.addAction(action)
            self._autosave_interval_actions.append(action)

        # Initialize menu state from settings
        QTimer.singleShot(0, self._update_autosave_menu_state)

        menu.addSeparator()

        # Preferences
        preferences_action = bind_action(
            self.tr("Pr&eferences..."),
            view_only=(
                "Opens Preferences; its Save writes the settings (counted) and this "
                "handler only applies them to the running app."
            ),
            parent=self,
            triggered=self._on_preferences,
        )
        preferences_action.setStatusTip(self.tr("Configure application settings and API keys"))
        self._set_action_icon(preferences_action, "preferences")
        menu.addAction(preferences_action)

    def _setup_view_menu(self, menu: QMenu) -> None:
        """Set up the View menu actions."""
        self._view_menu = menu  # the 3D workspace adds its submenu later (L1.3)
        self._assistant_action = bind_action(
            self.tr("Garden Assistant"), parent=self, shortcut="Ctrl+Shift+A",
            view_only="shows the assistant dock; it changes no plan data; plan changes happen only through existing operations",
            triggered=lambda checked: self.assistant_dock.setVisible(checked),
        )
        self._assistant_action.setCheckable(True)
        self._set_action_icon(self._assistant_action, "seedling")
        menu.addAction(self._assistant_action)
        menu.addSeparator()
        # Zoom In
        zoom_in_action = bind_action(
            self.tr("Zoom &In"), op="set_view_state", parent=self, triggered=self._on_zoom_in
        )
        zoom_in_action.setShortcut(QKeySequence("Ctrl++"))
        zoom_in_action.setStatusTip(self.tr("Zoom in on the canvas"))
        self._set_action_icon(zoom_in_action, "zoom_in")
        menu.addAction(zoom_in_action)

        # Zoom Out
        zoom_out_action = bind_action(
            self.tr("Zoom &Out"), op="set_view_state", parent=self, triggered=self._on_zoom_out
        )
        zoom_out_action.setShortcut(QKeySequence("Ctrl+-"))
        zoom_out_action.setStatusTip(self.tr("Zoom out on the canvas"))
        self._set_action_icon(zoom_out_action, "zoom_out")
        menu.addAction(zoom_out_action)

        # Fit to Window
        fit_action = bind_action(
            self.tr("&Fit to Window"), op="set_view_state", parent=self,
            triggered=self._on_fit_to_window,
        )
        fit_action.setShortcut(QKeySequence("Ctrl+0"))
        fit_action.setStatusTip(self.tr("Fit the entire canvas in the window"))
        self._set_action_icon(fit_action, "zoom_fit")
        menu.addAction(fit_action)

        menu.addSeparator()

        # Grouped submenus (#310, owner decision 2026-08-17): the flat list of
        # 22 toggles was hard to scan. Zoom | Snapping ▸ | Overlays ▸ | 3D View
        # | Panels (Fullscreen Preview) | Theme ▸ | Language ▸. Action attribute
        # names are unchanged — only the container moved.
        snap_menu = menu.addMenu(self.tr("&Snapping"))
        self._set_action_icon(snap_menu.menuAction(), "snapping")
        overlays_menu = menu.addMenu(self.tr("O&verlays"))
        self._set_action_icon(overlays_menu.menuAction(), "overlays")

        # Toggle Grid
        self.grid_action = bind_action(
            self.tr("Show &Grid"),
            op="set_view_state",
            parent=self,
            triggered=self._on_toggle_grid,
        )
        self.grid_action.setShortcut(QKeySequence("G"))
        self.grid_action.setCheckable(True)
        self.grid_action.setChecked(False)
        self.grid_action.setStatusTip(self.tr("Toggle grid visibility"))
        self._set_action_icon(self.grid_action, "grid")
        snap_menu.addAction(self.grid_action)

        # Toggle Snap
        self.snap_action = bind_action(
            self.tr("&Snap to Grid"),
            op="set_view_state",
            parent=self,
            triggered=self._on_toggle_snap,
        )
        self.snap_action.setShortcut(QKeySequence("S"))
        self.snap_action.setCheckable(True)
        self.snap_action.setChecked(True)
        self.snap_action.setStatusTip(self.tr("Toggle snap to grid"))
        self._set_action_icon(self.snap_action, "snap_grid")
        snap_menu.addAction(self.snap_action)

        # Toggle Object Snap
        self._object_snap_action = bind_action(
            self.tr("Snap to &Objects"),
            op="set_app_setting",
            parent=self,
            triggered=self._on_toggle_object_snap,
        )
        self._object_snap_action.setCheckable(True)
        self._object_snap_action.setChecked(True)
        self._object_snap_action.setStatusTip(self.tr("Toggle snap to object edges and centers"))
        self._set_action_icon(self._object_snap_action, "snap_objects")
        snap_menu.addAction(self._object_snap_action)

        # Toggle Midpoint Snap (Package A - US-A3)
        self._midpoint_snap_action = bind_action(
            self.tr("Snap to &Midpoints"),
            op="set_app_setting",
            parent=self,
            triggered=self._on_toggle_midpoint_snap,
        )
        self._midpoint_snap_action.setCheckable(True)
        self._midpoint_snap_action.setChecked(True)
        self._midpoint_snap_action.setStatusTip(
            self.tr("Toggle snap to the midpoint of any straight edge")
        )
        self._set_action_icon(self._midpoint_snap_action, "snap_midpoints")
        snap_menu.addAction(self._midpoint_snap_action)

        # Toggle Intersection Snap (Package A - US-A3)
        self._intersection_snap_action = bind_action(
            self.tr("Snap to &Intersections"),
            op="set_app_setting",
            parent=self,
            triggered=self._on_toggle_intersection_snap,
        )
        self._intersection_snap_action.setCheckable(True)
        self._intersection_snap_action.setChecked(True)
        self._intersection_snap_action.setStatusTip(
            self.tr("Toggle snap to intersections of straight edges")
        )
        self._set_action_icon(self._intersection_snap_action, "snap_intersections")
        snap_menu.addAction(self._intersection_snap_action)

        # Toggle Nearest Snap (Package B — US-B4). Fallback below the
        # other snap kinds; off by default so it doesn't surprise users.
        self._nearest_snap_action = bind_action(
            self.tr("Snap to &Nearest Point"),
            op="set_app_setting",
            parent=self,
            triggered=self._on_toggle_nearest_snap,
        )
        self._nearest_snap_action.setCheckable(True)
        self._nearest_snap_action.setChecked(False)
        self._nearest_snap_action.setStatusTip(
            self.tr("Toggle snap to the closest point on any visible edge or curve")
        )
        self._set_action_icon(self._nearest_snap_action, "snap_nearest")
        snap_menu.addAction(self._nearest_snap_action)

        # Toggle Perpendicular Snap (Package B — US-B5). Drops the
        # perpendicular foot from the active tool's anchor onto a
        # hovered edge; off by default.
        self._perpendicular_snap_action = bind_action(
            self.tr("Snap &Perpendicular"),
            op="set_app_setting",
            parent=self,
            triggered=self._on_toggle_perpendicular_snap,
        )
        self._perpendicular_snap_action.setCheckable(True)
        self._perpendicular_snap_action.setChecked(False)
        self._perpendicular_snap_action.setStatusTip(
            self.tr(
                "Toggle snap to the perpendicular foot from the last "
                "drawn point onto the nearest edge"
            )
        )
        self._set_action_icon(self._perpendicular_snap_action, "constraint_perpendicular")
        snap_menu.addAction(self._perpendicular_snap_action)

        # Toggle Tangent Snap (Package B — US-B6). Snaps to the tangent
        # point on a circle / arc from the active tool's anchor.
        self._tangent_snap_action = bind_action(
            self.tr("Snap &Tangent"),
            op="set_app_setting",
            parent=self,
            triggered=self._on_toggle_tangent_snap,
        )
        self._tangent_snap_action.setCheckable(True)
        self._tangent_snap_action.setChecked(False)
        self._tangent_snap_action.setStatusTip(
            self.tr(
                "Toggle snap to the tangent point on a circle or arc from "
                "the last drawn point"
            )
        )
        self._set_action_icon(self._tangent_snap_action, "snap_tangent")
        snap_menu.addAction(self._tangent_snap_action)

        # Toggle Dynamic Input (Package A - US-A4)
        self._dynamic_input_action = bind_action(
            self.tr("Enable &Dynamic Input"),
            op="set_app_setting",
            parent=self,
            triggered=self._on_toggle_dynamic_input,
        )
        self._dynamic_input_action.setCheckable(True)
        self._dynamic_input_action.setChecked(True)
        self._dynamic_input_action.setStatusTip(
            self.tr(
                "Toggle typed distance/angle input next to the cursor and in "
                "the status bar"
            )
        )
        self._set_action_icon(self._dynamic_input_action, "dynamic_input")
        snap_menu.addAction(self._dynamic_input_action)


        # 3D view (US-E6; since Phase 17 L1.9 the workspace's 3D pane, ADR-060): it
        # opens no window any more — it shows the 3D view beside the plan (Split).
        self._view3d_action = bind_action(
            self.tr("&3D View"), op="set_workspace_mode", parent=self,
            triggered=self._on_show_3d_view)
        self._view3d_action.setStatusTip(
            self.tr("Show the garden in 3D beside the plan, lit by the simulated sun")
        )
        self._set_action_icon(self._view3d_action, "view3d")
        menu.addAction(self._view3d_action)

        # Toggle Scale Bar
        self._scale_bar_action = bind_action(
            self.tr("Show Scale &Bar"),
            op="set_app_setting",
            parent=self,
            triggered=self._on_toggle_scale_bar,
        )
        self._scale_bar_action.setCheckable(True)
        self._scale_bar_action.setChecked(True)  # Updated from settings in _setup_central_widget
        self._scale_bar_action.setStatusTip(self.tr("Toggle the scale bar overlay on the canvas"))
        self._set_action_icon(self._scale_bar_action, "scale_bar")
        overlays_menu.addAction(self._scale_bar_action)

        # Toggle Labels
        self._labels_action = bind_action(
            self.tr("Show &Labels"),
            op="set_app_setting",
            parent=self,
            triggered=self._on_toggle_labels,
        )
        self._labels_action.setCheckable(True)
        self._labels_action.setChecked(True)  # Updated from settings in _setup_central_widget
        self._labels_action.setStatusTip(self.tr("Toggle object labels on the canvas"))
        self._set_action_icon(self._labels_action, "labels")
        overlays_menu.addAction(self._labels_action)

        # Toggle Constraints
        self._constraints_action = bind_action(
            self.tr("Show &Constraints"),
            op="set_app_setting",
            parent=self,
            triggered=self._on_toggle_constraints,
        )
        self._constraints_action.setCheckable(True)
        self._constraints_action.setChecked(True)  # Updated from settings in _setup_central_widget
        self._constraints_action.setStatusTip(self.tr("Toggle constraint dimension lines on the canvas"))
        self._set_action_icon(self._constraints_action, "constraints_overlay")
        overlays_menu.addAction(self._constraints_action)

        # Toggle Construction Geometry
        self._construction_action = bind_action(
            self.tr("Show C&onstruction Geometry"),
            op="set_view_state",
            parent=self,
            triggered=self._on_toggle_construction,
        )
        self._construction_action.setCheckable(True)
        self._construction_action.setChecked(True)
        self._construction_action.setStatusTip(self.tr("Toggle construction geometry visibility (excluded from exports)"))
        self._set_action_icon(self._construction_action, "construction_line")
        overlays_menu.addAction(self._construction_action)

        # Toggle Guide Lines
        self._guides_action = bind_action(
            self.tr("Show &Guide Lines"),
            op="set_view_state",
            parent=self,
            triggered=self._on_toggle_guides,
        )
        self._guides_action.setShortcut(QKeySequence(";"))
        self._guides_action.setCheckable(True)
        self._guides_action.setChecked(True)
        self._guides_action.setStatusTip(self.tr("Toggle ruler and guide lines (drag from ruler to create)"))
        self._set_action_icon(self._guides_action, "guides")
        overlays_menu.addAction(self._guides_action)

        # Toggle Companion Planting Warnings
        self._companion_warnings_action = bind_action(
            self.tr("Show Companion &Warnings"),
            op="set_view_state",
            parent=self,
            triggered=self._on_toggle_companion_warnings,
        )
        self._companion_warnings_action.setCheckable(True)
        self._companion_warnings_action.setChecked(True)
        self._companion_warnings_action.setStatusTip(
            self.tr("Highlight compatible and incompatible plants near the selected plant")
        )
        self._set_action_icon(self._companion_warnings_action, "companion_warnings")
        overlays_menu.addAction(self._companion_warnings_action)

        # Toggle Spacing Circles (US-11.2)
        self._spacing_circles_action = bind_action(
            self.tr("Show S&pacing Circles"),
            op="set_app_setting",
            parent=self,
            triggered=self._on_toggle_spacing_circles,
        )
        self._spacing_circles_action.setCheckable(True)
        self._spacing_circles_action.setChecked(True)
        self._spacing_circles_action.setStatusTip(
            self.tr("Show recommended spacing zones around plants")
        )
        self._set_action_icon(self._spacing_circles_action, "spacing_circles")
        overlays_menu.addAction(self._spacing_circles_action)

        # Toggle Soil Health Overlay (US-12.10b)
        self._soil_overlay_action = bind_action(
            self.tr("Soil &Health Overlay"),
            op="set_view_state",
            parent=self,
            triggered=self._on_toggle_soil_overlay,
        )
        self._soil_overlay_action.setShortcut(QKeySequence("Ctrl+Shift+H"))
        self._soil_overlay_action.setCheckable(True)
        self._soil_overlay_action.setChecked(False)
        self._soil_overlay_action.setStatusTip(
            self.tr("Tint beds by soil-health rating (excluded from exports)")
        )
        self._set_action_icon(self._soil_overlay_action, "soil_overlay")
        overlays_menu.addAction(self._soil_overlay_action)

        # Toggle Minimap (US-11.7)
        self._minimap_action = bind_action(
            self.tr("Show &Minimap"),
            op="set_view_state",
            parent=self,
            triggered=self._on_toggle_minimap,
        )
        self._minimap_action.setCheckable(True)
        self._minimap_action.setChecked(True)
        self._minimap_action.setStatusTip(
            self.tr("Show a minimap overview for quick navigation")
        )
        self._set_action_icon(self._minimap_action, "minimap")
        overlays_menu.addAction(self._minimap_action)

        # Toggle previous-season compare overlay (US-10.7)
        self._compare_overlay_action = bind_action(
            self.tr("Show P&revious Season Overlay"),
            op="set_view_state",
            parent=self,
            triggered=self._on_toggle_compare_overlay,
        )
        self._compare_overlay_action.setCheckable(True)
        self._compare_overlay_action.setChecked(False)
        self._compare_overlay_action.setEnabled(False)  # Enabled when overlay data is loaded
        self._compare_overlay_action.setStatusTip(
            self.tr("Overlay ghosted plant positions from the previous season")
        )
        self._set_action_icon(self._compare_overlay_action, "compare_overlay")
        overlays_menu.addAction(self._compare_overlay_action)

        menu.addSeparator()

        # Fullscreen Preview
        self._preview_action = bind_action(
            self.tr("Fullscreen &Preview"),
            op="set_view_state",
            parent=self,
            triggered=self._on_toggle_preview_mode,
        )
        self._preview_action.setShortcut(QKeySequence("F11"))
        self._preview_action.setCheckable(True)
        self._preview_action.setChecked(False)
        self._preview_action.setStatusTip(self.tr("Toggle fullscreen preview mode (hides all UI)"))
        self._set_action_icon(self._preview_action, "fullscreen")
        menu.addAction(self._preview_action)

        menu.addSeparator()

        # Theme submenu
        theme_menu = menu.addMenu(self.tr("&Theme"))
        # menuAction() carries the submenu's icon — one registration path.
        self._set_action_icon(theme_menu.menuAction(), "theme")

        # Light theme
        self._light_theme_action = bind_action(
            self.tr("&Light"),
            op="set_app_setting",
            parent=self,
            triggered=lambda: self._on_theme_changed(ThemeMode.LIGHT),
        )
        self._light_theme_action.setCheckable(True)
        self._light_theme_action.setStatusTip(self.tr("Use light color scheme"))
        theme_menu.addAction(self._light_theme_action)

        # Dark theme
        self._dark_theme_action = bind_action(
            self.tr("&Dark"),
            op="set_app_setting",
            parent=self,
            triggered=lambda: self._on_theme_changed(ThemeMode.DARK),
        )
        self._dark_theme_action.setCheckable(True)
        self._dark_theme_action.setStatusTip(self.tr("Use dark color scheme"))
        theme_menu.addAction(self._dark_theme_action)

        # System theme
        self._system_theme_action = bind_action(
            self.tr("&System"),
            op="set_app_setting",
            parent=self,
            triggered=lambda: self._on_theme_changed(ThemeMode.SYSTEM),
        )
        self._system_theme_action.setCheckable(True)
        self._system_theme_action.setStatusTip(self.tr("Follow system color scheme preference"))
        theme_menu.addAction(self._system_theme_action)

        # Initialize menu state from settings
        QTimer.singleShot(0, self._update_theme_menu_state)

        # Language submenu
        language_menu = menu.addMenu(self.tr("&Language"))
        self._set_action_icon(language_menu.menuAction(), "language")
        self._language_actions: dict[str, QAction] = {}

        from open_garden_planner.core.i18n import SUPPORTED_LANGUAGES

        for lang_code, native_name in SUPPORTED_LANGUAGES.items():
            action = bind_action(
                native_name,
                op="set_app_setting",
                parent=self,
                triggered=lambda _checked, lc=lang_code: self._on_language_changed(lc),
            )
            action.setCheckable(True)
            language_menu.addAction(action)
            self._language_actions[lang_code] = action

        # Initialize language menu state from settings
        QTimer.singleShot(0, self._update_language_menu_state)

    def _setup_plants_menu(self, menu: QMenu) -> None:
        """Set up the Plants menu actions."""
        insert_guild_action = bind_action(
            self.tr("Insert guild…"),
            op="insert_guild",
            parent=self,
            triggered=self._on_insert_guild,
        )
        self._set_action_icon(insert_guild_action, "companion")
        menu.addAction(insert_guild_action)
        # Search Plant Database
        search_action = bind_action(
            self.tr("&Search Plant Database"),
            op="apply_custom_species",
            shortcut=QKeySequence("Ctrl+K"),
            parent=self,
            triggered=self._on_search_plant_database,
        )
        search_action.setStatusTip(self.tr("Search for plant species in online databases"))
        self._set_action_icon(search_action, "plant_search")
        menu.addAction(search_action)

        menu.addSeparator()

        # Manage Custom Plants
        manage_custom_action = bind_action(
            self.tr("&Manage Custom Plants..."),
            view_only=(
                "Opens the custom plants window; its own buttons declare their writes."
            ),
            parent=self,
            triggered=self._on_manage_custom_plants,
        )
        manage_custom_action.setStatusTip(self.tr("View, edit, and delete your custom plant species"))
        self._set_action_icon(manage_custom_action, "plant_manage")
        menu.addAction(manage_custom_action)

        menu.addSeparator()

        # Check Companion Planting
        check_companion_action = bind_action(
            self.tr("Check &Companion Planting..."),
            view_only="Shows the companion planting report; nothing is written.",
            parent=self,
            triggered=self._on_check_companion_planting,
        )
        check_companion_action.setStatusTip(self.tr("Analyse the whole plan for companion planting compatibility"))
        self._set_action_icon(check_companion_action, "companion")
        menu.addAction(check_companion_action)

    def _setup_garden_menu(self, menu: QMenu) -> None:
        """Set up the Garden menu actions (US-12.10a - soil).

        The example of gate G7 (#815): each entry declares the operation it triggers,
        or why it changes no data (ui/operations/binding.py).
        """
        # Set default soil test (project-wide fallback when a bed has no own test)
        default_soil_action = bind_action(
            self.tr("&Set default soil test…"),
            op="record_soil_test",
            parent=self,
            triggered=self._on_set_default_soil_test,
        )
        default_soil_action.setStatusTip(
            self.tr("Set a project-wide soil test used when individual beds have none")
        )
        self._set_action_icon(default_soil_action, "soil_test")
        menu.addAction(default_soil_action)

        # Amendment plan (US-12.10c) — aggregated cross-bed shopping list.
        menu.addSeparator()
        amendment_plan_action = bind_action(
            self.tr("&Amendment Plan…"),
            view_only=(
                "Opens the Amendment Plan window, recommend_amendments for every bed; "
                "the window's own controls are separate entries, counted until #821."
            ),
            parent=self,
            triggered=self._on_amendment_plan,
        )
        amendment_plan_action.setStatusTip(
            self.tr("View amendment recommendations for deficient beds")
        )
        self._set_action_icon(amendment_plan_action, "amendment")
        menu.addAction(amendment_plan_action)

        # Shopping list (US-12.6)
        shopping_list_action = bind_action(
            self.tr("S&hopping List…"),
            view_only=(
                "Opens the Shopping List window, computed from the plan; the window's "
                "own controls are separate entries, counted until #821."
            ),
            parent=self,
            triggered=self._on_shopping_list,
        )
        shopping_list_action.setStatusTip(
            self.tr("Generate a shopping list of plants, seeds, and materials")
        )
        self._set_action_icon(shopping_list_action, "shopping_list")
        menu.addAction(shopping_list_action)

        menu.addSeparator()
        reference_point_action = bind_action(
            QCoreApplication.translate("ReferencePoints", "Reference point"),
            view_only=(
                "Arms the Reference point tool; the point is created by the tool's click, "
                "a plan write the other agent-parity gates count."
            ),
            parent=self,
            triggered=self._on_reference_point_tool,
        )
        self._set_action_icon(reference_point_action, "reference_point")
        menu.addAction(reference_point_action)

    def _setup_help_menu(self, menu: QMenu) -> None:
        """Set up the Help menu actions."""
        # Keyboard Shortcuts
        shortcuts_action = bind_action(
            self.tr("&Keyboard Shortcuts"),
            view_only="Shows the keyboard shortcuts reference.",
            parent=self,
            triggered=self._on_keyboard_shortcuts,
        )
        shortcuts_action.setShortcut(QKeySequence("F1"))
        shortcuts_action.setStatusTip(self.tr("Show keyboard shortcuts reference"))
        self._set_action_icon(shortcuts_action, "shortcuts")
        menu.addAction(shortcuts_action)

        # Connect AI Assistant (US-D1.6)
        connect_ai_action = bind_action(
            self.tr("Connect AI Assistant…"),
            view_only=(
                "Opens the Connect AI Assistant window; its own buttons are separate entries."
            ),
            parent=self,
            triggered=self._on_connect_ai_assistant,
        )
        connect_ai_action.setStatusTip(
            self.tr("Register this plan's MCP server with your AI assistant")
        )
        self._set_action_icon(connect_ai_action, "connect_ai")
        menu.addAction(connect_ai_action)

        menu.addSeparator()

        # About
        about_action = bind_action(
            self.tr("&About Open Garden Planner"),
            view_only="Shows the About window.",
            parent=self,
            triggered=self._on_about,
        )
        about_action.setStatusTip(self.tr("About this application"))
        self._set_action_icon(about_action, "about")
        menu.addAction(about_action)

        # About Qt
        about_qt_action = bind_action(
            self.tr("About &Qt"),
            view_only="Shows the About Qt window.",
            parent=self,
            triggered=QApplication.aboutQt,
        )
        self._set_action_icon(about_qt_action, "about_qt")
        menu.addAction(about_qt_action)


    def _setup_status_bar(self) -> None:
        """Set up the status bar with coordinate and zoom display."""
        from open_garden_planner.ui.widgets.coordinate_input_field import (
            CoordinateInputField,
        )

        status_bar = self.statusBar()

        # Coordinate label (left side, permanent). Every segment carries a
        # small themed icon (#310) so the bar scans as a row of instruments.
        self._coord_icon = self._make_icon_label(
            "status_coords", tooltip=self.tr("Cursor position"))
        status_bar.addPermanentWidget(self._coord_icon)
        self.coord_label = QLabel()
        self.update_coordinates(0.0, 0.0)
        units_notifier().profile_changed.connect(self._on_unit_system_changed)
        status_bar.addPermanentWidget(self.coord_label)

        # GPS readout of the cursor (#1041): shown only while the plan has a georeference.
        self.geo_label = QLabel()
        self.geo_label.setToolTip(self.tr("Cursor position as latitude, longitude"))
        self.geo_label.hide()
        status_bar.addPermanentWidget(self.geo_label)

        # Typed coordinate input (Package A US-A1/A2). Wired up after
        # _setup_central_widget runs (which creates canvas_view).
        self.coordinate_input_field: CoordinateInputField | None = None

        # Zoom label
        self._zoom_icon = self._make_icon_label(
            "status_zoom", tooltip=self.tr("Zoom level"))
        status_bar.addPermanentWidget(self._zoom_icon)
        self.zoom_label = QLabel("100%")
        status_bar.addPermanentWidget(self.zoom_label)

        # Selection info label
        self._selection_icon = self._make_icon_label(
            "select", tooltip=self.tr("Selection"))
        status_bar.addPermanentWidget(self._selection_icon)
        self.selection_label = QLabel(self.tr("No selection"))
        status_bar.addPermanentWidget(self.selection_label)

        # Tool label
        self._tool_icon = self._make_icon_label(
            "status_tool", tooltip=self.tr("Active tool"))
        status_bar.addPermanentWidget(self._tool_icon)
        self.tool_label = QLabel(self.tr("Select"))
        status_bar.addPermanentWidget(self.tool_label)

        # Location label
        self._location_icon = self._make_icon_label(
            "location", tooltip=self.tr("Garden location"))
        status_bar.addPermanentWidget(self._location_icon)
        self.location_label = QLabel(self.tr("No location set"))
        self.location_label.setToolTip(self.tr("Garden GPS location — use File > Set Garden Location to configure"))
        status_bar.addPermanentWidget(self.location_label)

        # Season label (US-10.7)
        self._season_icon = self._make_icon_label(
            "season", tooltip=self.tr("Season"))
        status_bar.addPermanentWidget(self._season_icon)
        self.season_label = QLabel(self.tr("Season: —"))
        self.season_label.setToolTip(self.tr("Current season year — use File > Manage Seasons to configure"))
        status_bar.addPermanentWidget(self.season_label)

        # Sun & shade simulation hint (US-E3/E4) — night / no-location notes.
        # Lives here, NOT on the sun toolbar: a variable-width label in the
        # toolbar's flow reflowed Qt's overflow popup and bumped the Animate
        # button to another row when the night text toggled (2026-07 fix).
        self._sun_hint_icon = self._make_icon_label("sun", tooltip=self.tr("Sun & shade simulation"))
        self._sun_hint_icon.setVisible(False)
        status_bar.addPermanentWidget(self._sun_hint_icon)
        self._sun_hint_label = QLabel("")
        set_text_role(self._sun_hint_label, color_role="caution")
        self._sun_hint_label.setStyleSheet("font-style: italic;")
        self._sun_hint_label.setVisible(False)
        # the icon follows the transient hint's visibility (Show/Hide events)
        self._sun_hint_label.installEventFilter(self)
        status_bar.addPermanentWidget(self._sun_hint_label)

        # Show ready message
        status_bar.showMessage(self.tr("Ready"))
        self._apply_status_bar_compact()

    def _apply_status_bar_compact(self) -> None:
        """Keep the status MESSAGE readable on a narrow window (#858).

        The permanent widgets sit on the right and the transient message gets
        what is left. Fixed minimum widths used to consume it: "Opened:" was
        clipped at 1280 px and the path at 1600 px. The optional segments now
        step aside — selection + tool + season below 1500 px, location below
        1200 — while the coordinates, zoom and the message keep their room.
        """
        width = self.width()
        compact = width < 1500
        for widget in (
            getattr(self, "_selection_icon", None), getattr(self, "selection_label", None),
            getattr(self, "_tool_icon", None), getattr(self, "tool_label", None),
            getattr(self, "_season_icon", None), getattr(self, "season_label", None),
        ):
            if widget is not None:
                widget.setVisible(not compact)
        narrow = width < 1200
        for widget in (
            getattr(self, "_location_icon", None), getattr(self, "location_label", None),
        ):
            if widget is not None:
                widget.setVisible(not narrow)

    def resizeEvent(self, event: QResizeEvent | None) -> None:
        super().resizeEvent(event)
        self._apply_status_bar_compact()

    def _setup_central_widget(self) -> None:
        """Set up the central widget area with canvas and sidebar panels."""
        from open_garden_planner.ui.widgets.coordinate_input_field import (
            CoordinateInputField,
        )

        # Create canvas scene and view
        self.canvas_scene = CanvasScene(width_cm=5000, height_cm=3000)
        self.canvas_view = CanvasView(self.canvas_scene)
        # The view wraps note pruning and item deletion in one compound step;
        # it needs the ProjectData-linked commands, not a signal that executes
        # them separately (round-8 review P1). The view's fallback signal
        # (journal_notes_batch_delete_requested) is for a bare view only: the app
        # always sets the factory, so it connects no slot to it (#826 group B).
        self.canvas_view.journal_note_command_factory = self._journal_note_commands_for
        # The ONE operation context (#813): the view's operations run with it.
        self.canvas_view.op_context = self._agent_host.op_context

        # Status-bar typed coordinate input (Package A US-A1/A2). Created
        # here so it can attach to the canvas_view's shared input buffer.
        self.coordinate_input_field = CoordinateInputField(
            self.canvas_view.coordinate_input_buffer, self
        )
        self.coordinate_input_field.commit_requested.connect(
            self.canvas_view.commit_typed_coordinate
        )
        # Insert between the coordinate label and the zoom label.
        status_bar = self.statusBar()
        # index 2/3: after the coordinate icon (0) and label (1) — #310 added
        # a pixmap label in front of every status segment
        status_bar.insertPermanentWidget(2, self._make_icon_label("status_input", tooltip=self.tr("Typed coordinate input")))
        status_bar.insertPermanentWidget(3, self.coordinate_input_field)

        # Three top toolbars on the same row, left → right:
        #   MainToolbar (core tools)
        #   ConstraintToolbar (CAD constraints)
        #   CategoryToolbar (object categories + global search)
        self.main_toolbar = MainToolbar(self)
        self.addToolBar(self.main_toolbar)

        self.constraint_toolbar = ConstraintToolbar(self)
        self.addToolBar(self.constraint_toolbar)

        self.category_toolbar = CategoryToolbar(self)
        self.addToolBar(self.category_toolbar)
        # ... while the window is wide enough: a toolbar that no longer fits
        # starts a row of its own instead of losing buttons to a popup (#796).
        self._toolbar_rows = ToolbarRows(
            self, (self.main_toolbar, self.constraint_toolbar, self.category_toolbar))

        # ── Companion planting service (shared by sidebar panel and highlights) ─
        self._companion_service = CompanionPlantingService()
        self._companion_warnings_enabled = True
        self._companion_radius_cm = 200.0  # 2 m default

        # ── Soil service (US-12.10a/b/d) — long-lived, shared by overlay & dialog ──
        self._soil_service = SoilService(self._project_manager)
        self.canvas_view.set_soil_service(self._soil_service)

        # Soil overlay parameter toolbar (US-12.10b) — hidden until overlay on.
        self._setup_soil_overlay_toolbar()

        # ── Crop rotation service (US-10.6) ──────────────────────────────────
        from open_garden_planner.services.crop_rotation_service import CropRotationService

        self._crop_rotation_service = CropRotationService()

        # Create sidebar panels
        self._setup_sidebar()

        # Create splitter for canvas and sidebar. The canvas area is the Plan / 3D /
        # Split workspace (Phase 17, ADR-060; the default since L1.9) — the canvas
        # inside it, and a 3D pane built the first time the user asks for 3D. The
        # workspace module imports no engine: Qt Quick 3D is loaded on that first
        # switch and never at start-up (the import scan pins it).
        from open_garden_planner.ui.view3d.workspace import Workspace

        self._workspace = Workspace(self.canvas_view, parent=self)
        bind_signal(self._workspace.ground_context_requested, self._on_ground_context,
                    op="set_surroundings")
        bind_signal(self.canvas_view.surroundings_requested, self._on_surroundings,
                    op="set_surroundings")
        # #944: choosing a concrete weather stores it in the plan: the set_3d_weather
        # operation the Weather menu runs does it (#826 group B); opening a plan applies
        # the stored choice without writing it back.
        self._save_ended_showcase = False
        self._main_splitter = QSplitter(Qt.Orientation.Horizontal)
        self._main_splitter.addWidget(self._workspace)
        # Route CanvasView's status messages to the window's status bar. This is
        # a signal connection rather than a parent lookup because the canvas's
        # parent is this QSplitter, which has no statusBar() — so the old
        # `self.parent().statusBar()` route resolved to nothing and every
        # set_status_message caller was silently dropped. #415 surfaced it.
        self.canvas_view.status_message.connect(self._show_status_message)
        self._main_splitter.addWidget(self.sidebar)
        self._main_splitter.setStretchFactor(0, 1)  # Canvas takes most space
        self._main_splitter.setStretchFactor(1, 0)  # Sidebar fixed width
        self._main_splitter.setHandleWidth(1)  # Minimal splitter handle
        # Set initial sizes: give sidebar 450px, canvas gets the rest
        self._main_splitter.setSizes([1000, _SIDEBAR_DEFAULT_WIDTH])
        splitter = self._main_splitter

        # Connect canvas signals to status bar updates
        self.canvas_view.coordinates_changed.connect(self.update_coordinates)
        self.canvas_view.zoom_changed.connect(self.update_zoom)

        # Connect view menu actions to canvas

        # Connect toolbars to canvas view: core tools, constraints, and the
        # category dropdowns + global search live on three separate toolbars.
        self.main_toolbar.tool_selected.connect(self._on_tool_selected)
        self.constraint_toolbar.tool_selected.connect(self._on_tool_selected)
        self.category_toolbar.tool_selected.connect(self._on_tool_selected)
        self.category_toolbar.item_selected.connect(self._on_gallery_item_selected)
        self.canvas_view.tool_changed.connect(self.update_tool)
        self.canvas_view.tool_type_changed.connect(self._sync_toolbar_state_by_type)
        bind_signal(
            self.canvas_view.import_background_image_requested,
            self._on_import_background_image,
            op="import_background_image",
        )
        # US-12.10a: bed → "Add soil test…" routes through CanvasView
        self.canvas_view.soil_test_requested.connect(self._on_soil_test_requested)
        # US-12.10e: bed top-right reminder badge → open dialog for that bed
        self.canvas_view.soil_test_badge_clicked.connect(
            self._on_soil_test_badge_clicked
        )
        # US-12.7: bed/plant → "Log Pest/Disease…" routes through CanvasView
        self.canvas_view.pest_log_requested.connect(self._on_pest_log_requested)
        self._project_manager.pest_logs_changed.connect(
            self._on_pest_logs_changed
        )
        # US-C1: bed/plant → "Log Harvest…" routes through CanvasView
        self.canvas_view.harvest_log_requested.connect(self._on_harvest_log_requested)
        # US-12.8: bed → "Plan Succession…" routes through CanvasView
        self.canvas_view.succession_plan_requested.connect(
            self._on_succession_plan_requested
        )
        self._project_manager.succession_plans_changed.connect(
            self._on_succession_plans_changed
        )
        # US-12.9: Journal Pin tool + pin double-click / delete
        self.canvas_view.journal_note_requested.connect(
            self._on_journal_note_placement
        )
        self.canvas_view.journal_note_edit_requested.connect(
            self._on_journal_note_edit
        )
        self.canvas_view.journal_note_delete_requested.connect(
            self._on_journal_note_delete
        )
        self._project_manager.garden_journal_notes_changed.connect(
            self._on_garden_journal_notes_changed
        )

        # Connect scene selection changes to status bar and panels
        self.canvas_scene.selectionChanged.connect(self._on_selection_changed)
        self.canvas_scene.selectionChanged.connect(self._update_properties_panel)
        self.canvas_scene.selectionChanged.connect(self._update_plant_database_panel)
        self.canvas_scene.selectionChanged.connect(self._update_companion_panel)
        self.canvas_scene.selectionChanged.connect(self._update_crop_rotation_panel)
        # Group drill-down changes the logical selection without a Qt selection
        # change, so the same consumers listen to the view's signal (#771).
        self.canvas_view.drill_down_changed.connect(self._on_selection_changed)
        self.canvas_view.drill_down_changed.connect(self._update_properties_panel)
        self.canvas_view.drill_down_changed.connect(self._update_plant_database_panel)
        self.canvas_view.drill_down_changed.connect(self._update_companion_panel)
        self.canvas_view.drill_down_changed.connect(self._update_crop_rotation_panel)
        self.canvas_view.drill_down_changed.connect(self._update_companion_highlights)

        # ── Companion planting highlights (US-10.2) ──────────────────────────
        # Debounce timer for drag updates (avoids re-querying on every pixel move)
        self._companion_update_timer = QTimer(self)
        self._companion_update_timer.setSingleShot(True)
        self._companion_update_timer.setInterval(60)
        self._companion_update_timer.timeout.connect(self._update_companion_highlights)
        self._companion_update_timer.timeout.connect(self._update_companion_panel)
        self.canvas_scene.selectionChanged.connect(self._update_companion_highlights)
        self.canvas_scene.changed.connect(self._on_scene_changed_for_companion)

        # ── Spacing circle overlap detection (US-11.2) ───────────────────────
        self._spacing_circles_enabled = True
        self._spacing_update_timer = QTimer(self)
        self._spacing_update_timer.setSingleShot(True)
        self._spacing_update_timer.setInterval(150)
        self._spacing_update_timer.timeout.connect(self._update_spacing_overlaps)
        self.canvas_scene.selectionChanged.connect(self._update_spacing_overlaps)
        self.canvas_scene.changed.connect(self._on_scene_changed_for_spacing)

        # ── Minimap overlay (US-11.7) ────────────────────────────────────────
        from open_garden_planner.ui.widgets.minimap_widget import MinimapWidget

        self._minimap = MinimapWidget(self.canvas_view, self.canvas_scene)

        # ── Sun & shade simulation (US-E3) ─────────────────────────────
        from open_garden_planner.core.showcase_moment import ShowcaseMoment
        from open_garden_planner.core.sim_clock import SimClock
        from open_garden_planner.ui.canvas.sun_shadow_controller import (
            SunShadowController,
        )
        from open_garden_planner.ui.widgets.sun_sim_toolbar import SunSimToolbar

        # Phase 17 L1.0 (ADR-053): ONE sim clock for the toolbar, the shadow
        # overlay, the heatmap and the 3D view — the plan's local date for
        # growth, its instant for the sun. Owned here. Its channels are Qt-free:
        # they hold bound methods weakly but do NOT disconnect a destroyed
        # QObject, so every subscriber lives as long as this window.
        # The plan's own zone, when its location names one (#945): the toolbar's
        # wall time, a tour's time range and the sun read the garden's clock,
        # not the computer's. No zone keeps the computer's behaviour.
        self._sim_clock = SimClock(
            tz=plan_timezone(self._project_manager.location)
        )
        # A shipped example is seen at its own moment and the user's reading
        # comes back with the next document or a save (#795); it writes this one
        # clock. A camera tour that moves the clock holds a reading too: the
        # showcase reads and re-bases that inner hold, so the two never
        # overwrite each other (``_tour_clock_hold``; the workspace was built
        # above, with its tours).
        self._showcase_moment = ShowcaseMoment(
            self._sim_clock, inner_hold=self._tour_clock_hold)
        self.canvas_scene.bind_plan_clock(self._sim_clock)
        self.canvas_scene.set_plant_location(self._project_manager.location)
        self._project_manager.location_changed.connect(self.canvas_scene.set_plant_location)
        self._sun_controller = SunShadowController(
            self.canvas_scene,
            lambda: self._project_manager.location,
            self,
            clock=self._sim_clock,
            north_provider=lambda: self._project_manager.north_angle_deg,
        )
        self._sun_controller.state_changed.connect(self._on_sun_state_changed)
        self._sun_toolbar = SunSimToolbar(
            self,
            scene=self.canvas_scene,
            now_provider=lambda: plan_now(self._project_manager.location),
        )
        self.addToolBarBreak()
        self.addToolBar(self._sun_toolbar)
        self._sun_toolbar.setVisible(True)
        # Toolbar-to-clock wiring runs via wire_toolbar_to_clock below (after
        # _sun_controller subscribes to instant_changed, #1102).
        bind_signal(
            self._sun_toolbar.location_requested, self._on_set_location, op="set_garden_location"
        )
        self._sun_toolbar.animation_toggled.connect(self._on_sun_animation_toggled)
        self._date_diagnostics_deferred = False
        location = self._project_manager.location or {}
        self._sun_toolbar.set_location_available(plan_place(location) is not None)
        # The sim instant is deliberately NOT persisted: the clock starts at the
        # current date/time on every app start, so a fresh simulation always
        # reflects today (FR-SUN-04).
        self._project_manager.location_changed.connect(
            self._on_location_changed_for_sun
        )

        # ── Hours-of-sun heatmap (US-E4/F4) — opt-in live updates ────────
        from open_garden_planner.ui.canvas.sun_heatmap import SunHeatmapController

        self._sun_heatmap = SunHeatmapController(
            self.canvas_scene,
            lambda: self._project_manager.location,
            self,
            north_provider=lambda: self._project_manager.north_angle_deg,
        )
        # While a map is shown the canvas carries its key, and the time-of-day
        # shadows are not painted (#794): the map is the day's total and
        # translucent, and the shadow of one instant under it reads as fewer
        # hours of sun. Solved all the same — the 3D drape keeps its polygons.
        self._sun_heatmap.computed.connect(self._on_sun_map_shown)
        from open_garden_planner.ui.sun_exposure_coordinator import SunExposureCoordinator

        self.sun_exposure_coordinator = SunExposureCoordinator(
            self.canvas_scene, self._sun_heatmap, self._sim_clock, self._project_manager,
            self._sun_toolbar, self.canopy_panel, self)
        self.canvas_view.command_manager.stack_changed.connect(self.sun_exposure_coordinator.schedule)

        # Sim clock fan-out (L1.0): a new plan DATE invalidates the daily heatmap;
        # any new instant moves the toolbar. (The 3D view listens to the clock
        # itself: Scene3DController regrows on a date and relights on an instant.) The overlay subscribes itself to instant_changed (constructed
        # above, so on that channel it re-solves before _on_sim_instant_changed;
        # date_changed — and with it _on_sim_date_changed — fires before both).
        # Through connect_qobject (L1.3, ADR-053 addendum): every QObject on the
        # clock is disconnected when Qt destroys it, not only when Python does.
        from open_garden_planner.ui.sim_clock_subscription import connect_qobject
        from open_garden_planner.ui.widgets.sun_sim_toolbar import wire_toolbar_to_clock

        connect_qobject(self._sim_clock.date_changed, self._on_sim_date_changed)
        wire_toolbar_to_clock(self._sun_toolbar, self._sim_clock)

        from open_garden_planner.ui.live_sun_map import LiveSunMap
        from open_garden_planner.ui.sun_export_gate import SunExportGate

        self._live_sun_map = LiveSunMap(
            self.canvas_scene, self._sim_clock, self._project_manager, self._sun_heatmap,
            self._sun_toolbar, self.canvas_view.command_manager, self)
        self._sun_export_gate = SunExportGate(self._live_sun_map, self._sun_toolbar, self)

        # ── 3D workspace (L1.3) — what its pipeline reads, and its View submenu ──
        self._workspace.connect_plan(
            self.canvas_scene,
            self._sim_clock,
            lambda: self._project_manager.location,
            self.canvas_view.command_manager,
            self._ui_state,
            north=lambda: self._project_manager.north_angle_deg,
        )
        self._project_manager.location_changed.connect(self._workspace.location_changed)
        self._project_manager.north_angle_changed.connect(self._on_north_angle_changed)
        # Analyze in 3D (Phase 17 L2, #386): the 3D ground shows the 2D analysis — the
        # shadow overlay's polygons and the heatmap's map, never a second computation —
        # and "Hours of Sun on the Ground" switches the shared Hours of Sun on.
        self._workspace.connect_analysis(self._sun_controller, self._sun_heatmap,
                                         self._live_sun_map)
        self._workspace.mode_changed.connect(self._on_workspace_mode_changed)
        # #736: an agent's unseen 3D engine may hold the window while it starts: say so
        self._workspace.agent_notice.connect(self._show_agent_notice)
        self._workspace.recording_status.connect(self._show_recording_status)
        # the director's cut (L6): a tour plays the clock itself, and saves like everything else
        self._workspace.capture.clock_wanted.connect(self._sun_toolbar.stop_animation)
        # a growth jump moves the date: the year animation would move it on at once
        self._workspace.date_wanted.connect(self._stop_year_animation)
        self._workspace.default_save_path = self._default_save_path
        # #737: named tours live in the plan, and every edit of them is one undo step
        self._workspace.capture.connect_tours(self._agent_host.op_context)
        workspace_menu = self._workspace.create_menu(self._view_menu)
        # every menu action carries an icon (#310) — the workspace's too, now that it is
        # in every window (L1.9); its own buttons keep their words (ToolButtonTextOnly)
        self._set_action_icon(workspace_menu.menuAction(), "view3d")
        for action, icon_name in zip(self._workspace.mode_actions(),
                                     ("tab_plan", "view3d", "compare_overlay"), strict=True):
            self._set_action_icon(action, icon_name)
        self._set_action_icon(self._workspace.reset_view_action, "zoom_fit")
        self._set_action_icon(self._workspace.walk_action, "walk")
        self._set_action_icon(self._workspace.capture.photo_action, "camera")
        self._set_action_icon(self._workspace.capture.tour_action, "path")
        self._view_menu.insertMenu(self._preview_action, workspace_menu)
        # The workspace lives inside the Garden Plan tab, but the View menu is
        # global (#539): a mode action selects the plan tab, so Alt+1/2/3 show the 3D
        # view instead of switching a hidden workspace. Since #835 that is the
        # operation's job (``set_workspace_mode`` switches the mode and the tab, for the
        # menu and for the agent alike), through ``OpContext.show_plan_tab``.

        # ── Find & Replace panel (US-11.24) ──────────────────────────────────
        from open_garden_planner.ui.panels.find_replace_panel import FindReplacePanel

        self._find_panel = FindReplacePanel(self.canvas_view, parent=self)

        # Connect delete action to canvas
        bind_signal(
            self._delete_action.triggered,
            self.canvas_view._delete_selected_items,
            op="delete_objects",
        )

        # Connect undo/redo action enable state to command manager
        cmd_mgr = self.canvas_view.command_manager
        cmd_mgr.stack_changed.connect(self.canvas_scene.refresh_timeline)
        cmd_mgr.can_undo_changed.connect(self._undo_action.setEnabled)
        cmd_mgr.can_redo_changed.connect(self._redo_action.setEnabled)

        # Mark project dirty on any stack mutation — execute AND undo/redo.
        # command_executed only fires on execute, so wiring mark_dirty there left
        # undo/redo silently "clean" (issue #209). stack_changed covers all three.
        cmd_mgr.stack_changed.connect(self._project_manager.mark_dirty)

        # Refresh dependent panels after any stack mutation (add/remove/edit/
        # undo/redo). stack_changed fires exactly once per execute/register_applied
        # /undo/redo — unlike command_executed (which misses undo/redo) and the
        # can_undo/redo_changed booleans (which fire redundantly and exist only to
        # drive the toolbar Undo/Redo actions, wired at 1086-1087). A single
        # stack_changed wiring collapses the former three-signal fan-out to one
        # refresh per command and gives correct undo/redo coverage.
        cmd_mgr.stack_changed.connect(self.constraints_panel.refresh)

        # Sun shadow overlay: metadata-only edits (e.g. an object-height change)
        # repaint nothing, so scene.changed alone would miss them — stack_changed
        # closes that gap; the controller's snapshot key makes duplicates free.
        cmd_mgr.stack_changed.connect(self._sun_controller.schedule_recompute)

        # Properties panel: defer via QTimer.singleShot to avoid rebuilding mid
        # spin-box interaction. The panel itself only rebuilds when the selection
        # changes; an unchanged selection refreshes values in place (#206/#222).
        cmd_mgr.stack_changed.connect(
            lambda: QTimer.singleShot(0, self._update_properties_panel)
        )

        # Plant database panel: refresh on undo/redo too — e.g. undoing a species
        # assignment while the plant stays selected. Without this it was wired
        # only to selectionChanged/object_type_changed, so an undo/redo left the
        # species details stale until reselection. set_selected_items uses an
        # incremental toggle-visibility update, so this is cheap.
        cmd_mgr.stack_changed.connect(
            lambda: QTimer.singleShot(0, self._update_plant_database_panel)
        )

        # Companion + crop-rotation panels reflect command-mutated state (species,
        # reparent, nearby plants) — refresh on undo/redo too, not just on
        # selectionChanged (#225). Cheap list rebuilds, no editable fields.
        cmd_mgr.stack_changed.connect(self._update_companion_panel)
        cmd_mgr.stack_changed.connect(self._update_crop_rotation_panel)

        # ── Tab-based main window (US-8.7) ──────────────────────────────────────
        self._tab_widget = QTabWidget()
        self._tab_widget.setDocumentMode(True)

        # Tab 0: Garden Plan (existing canvas + sidebar)
        self._tab_widget.addTab(splitter, self.tr("Garden Plan"))
        self._set_tab_icon(splitter, "tab_plan")

        # Tab 1: Planting Calendar (US-8.5)
        self.calendar_view = PlantingCalendarView(self.canvas_scene, self._project_manager)
        from open_garden_planner.services.forecast_holder import ForecastHolder
        self._forecast_holder = ForecastHolder(self)
        self.calendar_view.set_forecast_holder(self._forecast_holder)
        self.canvas_scene.document_replaced.connect(self._forecast_holder.invalidate)
        # The planting-calendar tab carries its own status messages (a refused
        # propagation date, #415). It shares the canvas's scene, but a tab
        # message should come from the tab rather than from the canvas view.
        self.calendar_view.status_message.connect(self._show_status_message)
        self.calendar_view.set_soil_service(self._soil_service)
        self.calendar_view.set_operation_context(self._agent_host.op_context)
        self._tab_widget.addTab(self.calendar_view, self.tr("Planting Calendar"))
        self._set_tab_icon(self.calendar_view, "tab_calendar")

        # Tab 2: Seed Inventory (US-9.4)
        self.seed_inventory_view = SeedInventoryView()
        self.seed_inventory_view.set_canvas_scene(self.canvas_scene)  # US-9.6: bidirectional links
        self._tab_widget.addTab(self.seed_inventory_view, self.tr("Seed Inventory"))
        self._set_tab_icon(self.seed_inventory_view, "seedling")

        # Tab: Tasks (US-C2, #188) — appended last (keeps existing tab indices,
        # the frost-badge setCurrentIndex(1), and Ctrl+1..4 valid).
        self.tasks_view = TasksView(self.canvas_scene, self._project_manager)
        self.tasks_view.set_soil_service(self._soil_service)
        self.tasks_view.set_operation_context(self._agent_host.op_context)
        self._tab_widget.addTab(self.tasks_view, self.tr("Tasks"))
        self._set_tab_icon(self.tasks_view, "tab_tasks")

        # Tab: Harvest (US-C1, #188) — appended last (keeps existing tab indices
        # and the frost-badge setCurrentIndex(1) valid).
        self.harvest_view = HarvestView(self.canvas_scene, self._project_manager)
        self.harvest_view.set_operation_context(self._agent_host.op_context)
        self._tab_widget.addTab(self.harvest_view, self.tr("Harvest"))
        self._set_tab_icon(self.harvest_view, "tab_harvest")

        # Keyboard shortcuts: Ctrl+1 / Ctrl+2 / Ctrl+3 to switch tabs.
        # (The "Layout / Paper Space" tab was dropped — `pdf_report_service`
        # already produces multi-page PDFs at chosen paper sizes, so a
        # second-space CAD-style print workflow added no value on top.)
        tab0_shortcut = bind_action(
            "", op="set_view_state", parent=self,
            triggered=lambda: self._run_set_view_state(tab="plan", hide_recording=True),
        )
        tab0_shortcut.setShortcut(QKeySequence("Ctrl+1"))
        self.addAction(tab0_shortcut)
        tab1_shortcut = bind_action(
            "", op="set_view_state", parent=self,
            triggered=lambda: self._run_set_view_state(tab="calendar", hide_recording=True),
        )
        tab1_shortcut.setShortcut(QKeySequence("Ctrl+2"))
        self.addAction(tab1_shortcut)
        tab2_shortcut = bind_action(
            "", op="set_view_state", parent=self,
            triggered=lambda: self._run_set_view_state(tab="seeds", hide_recording=True),
        )
        tab2_shortcut.setShortcut(QKeySequence("Ctrl+3"))
        self.addAction(tab2_shortcut)

        # Refresh calendar on tab switch and on canvas/location/status changes.
        # The calendar now uses a debounced schedule_refresh() that skips work
        # while its tab is hidden, so it can be wired to stack_changed (covers
        # undo/redo) without the heavyweight churn #210 flagged — fixes #225.
        self._tab_widget.currentChanged.connect(self._on_tab_changed)
        # the weather holder follows the place at once, also while this tab is hidden
        # (its refresh is skipped then): a fetch for the old place is cancelled (PF-LIF-12, #693)
        self._project_manager.location_changed.connect(self._on_location_changed_for_forecast)
        self._project_manager.location_changed.connect(self.calendar_view.follow_location)
        self._project_manager.location_changed.connect(
            lambda _: self.calendar_view.schedule_refresh()
        )
        self._project_manager.task_states_changed.connect(
            lambda _: self.calendar_view.schedule_refresh()
        )
        cmd_mgr.stack_changed.connect(lambda: self.calendar_view.schedule_refresh())

        # Highlight plant on canvas when user clicks a dashboard task (US-8.6)
        self.calendar_view.highlight_species.connect(self._on_highlight_species)

        # Frost alert badge in the tab-bar corner (US-12.2)
        self._frost_badge = QPushButton(self._tab_widget)
        self._frost_badge.setFlat(True)
        self._frost_badge.setFixedHeight(24)
        self._frost_badge.setToolTip(self.tr("Frost alert — click to view details in Planting Calendar"))
        bind_signal(
            self._frost_badge.clicked,
            lambda: self._tab_widget.setCurrentIndex(1),
            view_only="Shows the Planting Calendar tab.",
        )
        self._frost_badge.hide()
        # The tab bar's corner holds the frost badge and, left of it, the
        # workspace's Plan / 3D / Split switch: on the tab row it covers nothing
        # of the plan (it floated over the canvas's top-left corner, #796). The
        # switch belongs to the Garden Plan tab, so its holder shows there only.
        corner = QWidget(self._tab_widget)
        corner_row = QHBoxLayout(corner)
        corner_row.setContentsMargins(0, 0, 0, 0)
        corner_row.setSpacing(8)
        self._mode_switch_holder = QWidget(corner)
        holder_row = QHBoxLayout(self._mode_switch_holder)
        holder_row.setContentsMargins(0, 0, 0, 0)
        holder_row.addWidget(self._workspace.adopt_mode_switch())
        corner_row.addWidget(self._mode_switch_holder)
        corner_row.addWidget(self._frost_badge)
        self._tab_widget.setCornerWidget(corner, Qt.Corner.TopRightCorner)
        self.calendar_view.frost_alert_ready.connect(self._on_frost_alert_ready)

        # ── Tasks tab wiring (US-C2, #188) ───────────────────────────────────
        # Ctrl shortcut for the Tasks tab — resolve its index (don't hardcode).
        tasks_shortcut = bind_action(
            "",
            view_only="Shows the Tasks tab.",
            parent=self,
            triggered=lambda: self._tab_widget.setCurrentIndex(
                self._tab_widget.indexOf(self.tasks_view)
            ),
        )
        tasks_shortcut.setShortcut(QKeySequence("Ctrl+4"))  # contiguous 1–5 (#310)
        self.addAction(tasks_shortcut)
        # Reuse the calendar's single weather fetch for frost tasks.
        self.calendar_view.frost_alerts_ready.connect(self.tasks_view.set_frost_alerts)
        # ... and for the 3D view's "Today's Weather" (Phase 17 L5.3, #693):
        # 3D view reads from the app-level forecast holder; when fresh, re-emits synchronously without fetch
        self._forecast_holder.forecast_days_ready.connect(self._workspace.set_weather_forecast)
        self._workspace.forecast_wanted.connect(lambda: self._forecast_holder.request_forecast(force=False))
        # Keep calendar_view.forecast_days_ready in sync for external subscribers/tests
        self._forecast_holder.forecast_days_ready.connect(self.calendar_view.forecast_days_ready.emit)
        # ...and keep an application-owned copy for the agent's PlanState build
        # (US-D3.3). Reading `tasks_view._frost_alerts` from here would couple
        # the agent path to a private attribute of a widget; this is the same
        # signal, fanned out to both consumers.
        self.calendar_view.frost_alerts_ready.connect(self._on_frost_alerts_ready)
        # Regenerate (debounced inside the view) on relevant project changes.
        self._project_manager.location_changed.connect(
            lambda _: self.tasks_view.schedule_refresh()
        )
        self._project_manager.task_states_changed.connect(
            lambda _: self.tasks_view.schedule_refresh()
        )
        self._project_manager.manual_tasks_changed.connect(
            lambda _: self.tasks_view.schedule_refresh()
        )
        self._project_manager.succession_plans_changed.connect(
            lambda _: self.tasks_view.schedule_refresh()
        )
        cmd_mgr.command_executed.connect(lambda _: self.tasks_view.schedule_refresh())
        # Task → canvas navigation.
        self.tasks_view.navigate_to_bed.connect(self._on_navigate_to_bed)
        self.tasks_view.navigate_to_species.connect(self._on_highlight_species)
        self.tasks_view.navigate_to_items.connect(self._on_navigate_to_items)

        # ── Harvest tab wiring (US-C1, #188) ─────────────────────────────────
        harvest_shortcut = bind_action(
            "",
            view_only="Shows the Harvest tab.",
            parent=self,
            triggered=lambda: self._tab_widget.setCurrentIndex(
                self._tab_widget.indexOf(self.harvest_view)
            ),
        )
        harvest_shortcut.setShortcut(QKeySequence("Ctrl+5"))  # contiguous 1–5 (#310)
        self.addAction(harvest_shortcut)
        # Regenerate (debounced inside the view) when harvest logs change or on
        # undo/redo (stack_changed); skipped while the tab is hidden.
        self._project_manager.harvest_logs_changed.connect(
            lambda _: self.harvest_view.schedule_refresh()
        )
        cmd_mgr.stack_changed.connect(lambda: self.harvest_view.schedule_refresh())
        self.harvest_view.navigate_to_species.connect(self._on_highlight_species)

        # Wrap tab widget + update/reminder bars in a container
        self._update_bar = UpdateBar(self)
        self._update_bar.skip_version_requested.connect(self._on_skip_version)
        # Overdue-task reminder bar (US-C2, #188) — persistent, dismissible.
        self._task_reminder_bar = TaskReminderBar(self)
        self._task_reminder_bar.show_tasks_requested.connect(
            lambda: self._tab_widget.setCurrentIndex(
                self._tab_widget.indexOf(self.tasks_view)
            )
        )
        container = QWidget()
        container_layout = QVBoxLayout(container)
        container_layout.setContentsMargins(0, 0, 0, 0)
        container_layout.setSpacing(0)
        container_layout.addWidget(self._update_bar)
        container_layout.addWidget(self._task_reminder_bar)
        container_layout.addWidget(self._tab_widget)
        self.setCentralWidget(container)

        # Initial zoom display
        self.update_zoom(self.canvas_view.zoom_percent)

        # Initial tool display
        self.update_tool(self.tr("Select"))

        # Initial selection display
        self.update_selection(0, [])

        # Initialize shadow, scale bar, labels, constraints, and object snap state from settings
        QTimer.singleShot(0, self._init_scale_bar_from_settings)
        QTimer.singleShot(0, self._init_labels_from_settings)
        QTimer.singleShot(0, self._init_constraints_from_settings)
        QTimer.singleShot(0, self._init_object_snap_from_settings)
        QTimer.singleShot(0, self._init_spacing_circles_from_settings)
        QTimer.singleShot(0, self._init_touch_gestures_from_settings)

    def _show_status_message(self, message: str, duration_ms: int = 0) -> None:
        """Show ``message`` in the window's status bar (CanvasView's route).

        The single sink for both ``CanvasView.status_message`` and
        ``PlantingCalendarView.status_message``. Kept as a method rather than
        connecting straight to ``statusBar().showMessage`` so there is one place
        to stub or instrument it.

        ``tests/integration/test_status_message_route.py`` asserts the delivery
        chain end to end; it does not stub THIS method, so the earlier claim that
        it did was wrong.

        Args:
            message: The text to display.
            duration_ms: How long to show it; 0 leaves it until replaced.
        """
        self.statusBar().showMessage(message, duration_ms)

    def _show_agent_notice(self, text: str) -> None:
        """#736: "An AI assistant is preparing a 3D picture…" while an agent's unseen 3D
        engine starts and builds — the work may hold the window, so the message is
        PAINTED at once (``repaint``: no event loop runs) — and cleared after, unless a
        newer message replaced it meanwhile."""
        status_bar = self.statusBar()
        if status_bar is None:
            return
        if text:
            self._agent_notice_text = text
            status_bar.showMessage(text)
            status_bar.repaint()
            return
        shown = self._agent_notice_text
        if shown and status_bar.currentMessage() == shown:
            status_bar.clearMessage()
        self._agent_notice_text = ""

    def _stop_year_animation(self) -> None:
        """A growth jump moves the plan date (#824/#835 review r6): the sun toolbar's YEAR
        animation would move it on at its next tick and so end the jump; it stops, as a
        day sweep does. A day animation moves only the time and keeps playing."""
        from open_garden_planner.core.playback import PlaybackMode

        toolbar = self._sun_toolbar
        if toolbar.animation_active and toolbar.playback_mode is PlaybackMode.YEAR:
            toolbar.stop_animation()

    def _show_recording_status(self, text: str) -> None:
        """#835 review: the status bar's word on a camera tour that records a file (it
        waits while the 3D view is hidden, or a 3D control waited for it); cleared after,
        unless a newer message replaced it meanwhile."""
        status_bar = self.statusBar()
        if status_bar is None:
            return
        if text:
            self._recording_status_text = text
            status_bar.showMessage(text)
            return
        shown = getattr(self, "_recording_status_text", "")
        if shown and status_bar.currentMessage() == shown:
            status_bar.clearMessage()
        self._recording_status_text = ""

    def _setup_sidebar(self) -> None:
        """Set up the right sidebar with collapsible panels."""
        # Create sidebar container
        self.sidebar = QWidget()
        sidebar_layout = QVBoxLayout(self.sidebar)
        sidebar_layout.setContentsMargins(0, 0, 0, 0)
        sidebar_layout.setSpacing(4)

        # Properties Panel (collapsible) - first in the sidebar since the
        # Object Gallery moved into the top toolbar (category dropdowns).
        self.properties_panel = PropertiesPanel(
            command_manager=self.canvas_view.command_manager, scene=self.canvas_scene
        )
        bind_signal(self.properties_panel.surroundings_requested, self._on_surroundings,
                    op="set_surroundings")
        # Re-evaluate all three contextual panels when the selected item's type
        # changes (e.g. tree → house): each may need to show or hide. Companion is
        # included explicitly so its visibility does not rely on the incidental
        # stack_changed signal alone.
        self.properties_panel.object_type_changed.connect(self._update_plant_database_panel)
        self.properties_panel.object_type_changed.connect(self._update_companion_panel)
        self.properties_panel.object_type_changed.connect(self._update_crop_rotation_panel)
        props_panel = CollapsiblePanel(self.tr("Properties"), self.properties_panel, expanded=True)
        sidebar_layout.addWidget(props_panel)

        # 3. Layers Panel (collapsible)
        self.layers_panel = LayersPanel()
        self.layers_panel.set_layers(self.canvas_scene.layers)

        # Connect layers panel signals. All layer mutations are routed through
        # undoable commands created here; the panel itself never mutates layers.
        self.layers_panel.active_layer_changed.connect(self._on_active_layer_changed)
        self.layers_panel.layer_visibility_changed.connect(self._on_layer_visibility_change_requested)
        self.layers_panel.layer_lock_changed.connect(self._on_layer_lock_change_requested)
        # Live slider preview is non-undoable; the drag commits once on release.
        self.layers_panel.layer_opacity_changed.connect(self.canvas_scene.preview_layer_opacity)
        self.layers_panel.layer_opacity_committed.connect(self._on_layer_opacity_committed)
        self.layers_panel.layers_reordered.connect(self._on_layers_reordered)
        self.layers_panel.layer_renamed.connect(self._on_layer_renamed)
        self.layers_panel.layer_deleted.connect(self._on_layer_deleted)
        self.layers_panel.layer_add_requested.connect(self._on_layer_add_requested)
        bind_signal(
            self.layers_panel.food_forest_requested,
            self._on_food_forest_requested,
            op="create_food_forest_layers",
        )
        bind_signal(
            self.layers_panel.auto_assignment_requested,
            self._on_auto_assignment_requested,
            op="set_permaculture_auto_assign",
        )
        self._project_manager.permaculture_assignment_changed.connect(self.layers_panel.set_auto_assignment)

        # Connect scene layer changes to panel
        self.canvas_scene.layers_changed.connect(lambda: self.layers_panel.set_layers(self.canvas_scene.layers))
        self.canvas_scene.layer_auto_unhidden.connect(self._on_layer_auto_unhidden)
        # Keep the panel selection in sync when the active layer changes from
        # outside the panel (e.g. undo/redo of layer commands).
        self.canvas_scene.active_layer_changed.connect(self._on_scene_active_layer_changed)

        layers_panel = CollapsiblePanel(self.tr("Layers"), self.layers_panel, expanded=True)
        sidebar_layout.addWidget(layers_panel)

        # 4. Constraints Panel (collapsible) - manage distance constraints
        self.constraints_panel = ConstraintsPanel()
        self.constraints_panel.set_scene(self.canvas_scene)
        self.constraints_panel.constraint_selected.connect(
            self._on_constraint_selected
        )
        self.constraints_panel.constraint_edit_requested.connect(
            self._on_constraint_edit_requested
        )
        self.constraints_panel.constraint_delete_requested.connect(
            self._on_constraint_delete_requested
        )
        self.constraints_panel.constraints_delete_requested.connect(
            self._on_constraints_delete_requested
        )
        constraints_collapsible = CollapsiblePanel(
            self.tr("Constraints"), self.constraints_panel, expanded=False
        )
        # Delete-all button lives in the header, aligned with individual row × buttons.
        # The panel owns it (icon, theme, enabled state); only the place and the
        # tooltip are the window's.
        delete_all_btn = self.constraints_panel.delete_all_button
        delete_all_btn.setToolTip(self.tr("Delete all constraints"))
        constraints_collapsible.add_header_widget(delete_all_btn)
        sidebar_layout.addWidget(constraints_collapsible)

        # 5. Plant Search Panel (collapsible) - for finding plants in the project
        self.plant_search_panel = PlantSearchPanel()
        self.plant_search_panel.set_canvas_scene(self.canvas_scene)

        # Debounce timer so the very chatty QGraphicsScene.changed signal does not
        # rebuild the whole list on every repaint (which tore down rows mid-click and
        # made selection flaky - issue #212).
        self._plant_search_refresh_timer = QTimer(self)
        self._plant_search_refresh_timer.setSingleShot(True)
        self._plant_search_refresh_timer.setInterval(150)
        self._plant_search_refresh_timer.timeout.connect(self._refresh_plant_search_panel)

        # Connect scene changes to (debounced) refresh of the plant list
        self.canvas_scene.changed.connect(self._on_scene_changed_for_plant_search)

        plant_search_collapsible = CollapsiblePanel(self.tr("Find Plants"), self.plant_search_panel, expanded=False)
        sidebar_layout.addWidget(plant_search_collapsible)

        # 5b. Plant Lists Panel (collapsible, US-G4, issue #320)
        self.plant_lists_panel = PlantListsPanel(canvas_scene=self.canvas_scene)
        plant_lists_collapsible = CollapsiblePanel(
            self.tr("Plant Lists"), self.plant_lists_panel, expanded=False
        )
        sidebar_layout.addWidget(plant_lists_collapsible)

        # 6. Plant Details Panel (collapsible) - only shown when a plant is selected
        self.plant_database_panel = PlantDatabasePanel()
        self._project_manager.before_save.connect(self._flush_pending_panel_edits)
        with contextlib.suppress(Exception):
            self.plant_database_panel.set_command_manager(
                self.canvas_view.command_manager
            )
        bind_signal(
            self.plant_database_panel.search_button.clicked,
            self._on_search_plant_database,
            op="apply_species_record",
        )
        self.plant_details_collapsible = CollapsiblePanel(self.tr("Plant Details"), self.plant_database_panel, expanded=True)
        sidebar_layout.addWidget(self.plant_details_collapsible)

        # 7. Companion Planting Panel (collapsible, US-10.3) — only shown for plant selection
        self.companion_panel = CompanionPanel(self._companion_service)
        self.companion_panel.set_canvas_scene(self.canvas_scene)
        self.companion_panel.set_radius_cm(self._companion_radius_cm)
        self.companion_panel.highlight_species_requested.connect(
            self._on_companion_highlight_species
        )
        self.companion_collapsible = CollapsiblePanel(
            self.tr("Companion Planting"), self.companion_panel, expanded=True
        )
        sidebar_layout.addWidget(self.companion_collapsible)

        # 8. Crop Rotation Panel (collapsible, US-10.6) — only shown for bed selection
        self.crop_rotation_panel = CropRotationPanel(self._crop_rotation_service)
        self.crop_rotation_panel.set_project_manager(self._project_manager)
        self.crop_rotation_panel.set_operation_context(self._agent_host.op_context)
        self.crop_rotation_collapsible = CollapsiblePanel(
            self.tr("Crop Rotation"), self.crop_rotation_panel, expanded=True
        )
        sidebar_layout.addWidget(self.crop_rotation_collapsible)

        # 9. Active Pest/Disease overview (US-12.7)
        self.pest_overview_panel = PestOverviewPanel()
        self.pest_overview_panel.item_activated.connect(
            self._on_pest_log_requested
        )
        self.pest_overview_collapsible = CollapsiblePanel(
            self.tr("Active Pest/Disease Issues"),
            self.pest_overview_panel,
            expanded=True,
        )
        sidebar_layout.addWidget(self.pest_overview_collapsible)

        # 10. Garden journal (US-12.9) — map-linked notes browser
        self.journal_panel = JournalPanel()
        self.journal_panel.note_activated.connect(self._on_journal_note_activated)
        self.journal_collapsible = CollapsiblePanel(
            self.tr("Garden Journal"),
            self.journal_panel,
            expanded=False,
        )
        sidebar_layout.addWidget(self.journal_collapsible)

        # Route every panel through the SidebarController (US-226 accordion):
        # all bars start collapsed; hover peeks them open in place, a title click
        # toggles them open/closed. Panels keep a fixed canonical order (they are
        # never reparented) and grow to their content height when open, the
        # sidebar scrolling on overflow. add_panel call order defines the order —
        # selection-related panels sit directly under Properties, then plan
        # tools, then garden state. The controller owns all layout/state; no
        # per-panel expand persistence (always collapsed at startup). See
        # ADR-030 / arc42 §8.17.
        canonical_panels: list[tuple[str, CollapsiblePanel]] = [
            ("properties", props_panel),
            ("plant_details", self.plant_details_collapsible),
            ("companion", self.companion_collapsible),
            ("crop_rotation", self.crop_rotation_collapsible),
            ("layers", layers_panel),
            ("constraints", constraints_collapsible),
            ("pest_overview", self.pest_overview_collapsible),
            ("plant_search", plant_search_collapsible),
            ("plant_lists", plant_lists_collapsible),
            ("journal", self.journal_collapsible),
        ]
        from open_garden_planner.ui.guild_coordinator import GuildCoordinator
        from open_garden_planner.ui.panels.diagnostics_panel import DiagnosticsPanel
        from open_garden_planner.ui.panels.guilds_panel import GuildsPanel

        self.diagnostics_panel = DiagnosticsPanel(self.canvas_scene)
        self.diagnostics_collapsible = CollapsiblePanel(self.tr("Diagnostics"), self.diagnostics_panel, expanded=False)
        canonical_panels.append(("diagnostics", self.diagnostics_collapsible))
        self.guilds_panel = GuildsPanel(self.canvas_scene)
        self.companion_panel.layout().addWidget(self.guilds_panel)
        self.guild_coordinator = GuildCoordinator(self.canvas_scene, self.canvas_view.command_manager,
                                                  self.diagnostics_panel, self.guilds_panel, self)
        from open_garden_planner.ui.diagnostics_coordinator import DiagnosticsCoordinator
        from open_garden_planner.ui.panels.canopy_panel import CanopyPanel

        self.diagnostics_coordinator = DiagnosticsCoordinator(
            self.canvas_scene, self.canvas_view.command_manager, self.diagnostics_panel, self)
        self.canopy_panel = CanopyPanel(self.canvas_scene)
        self.plant_database_panel.info_layout.insertWidget(
            self.plant_database_panel.info_layout.count() - 1, self.canopy_panel)
        # Detach each panel from the scratch build layout before handing it to the
        # controller (panels were addWidget'd above purely to set their parent).
        for _key, panel in canonical_panels:
            sidebar_layout.removeWidget(panel)

        self._sidebar_controller = SidebarController()
        for key, panel in canonical_panels:
            self._sidebar_controller.add_panel(key, panel)  # registers COLLAPSED
        # The selection-driven panels have nothing to show until a matching item
        # is selected — hide their bars entirely until then (restored pre-US-226
        # behaviour; the selection updaters re-show them on a relevant selection).
        for key in ("plant_details", "companion", "crop_rotation"):
            self._sidebar_controller.set_panel_visible(key, False)

        sidebar_layout.addWidget(self._sidebar_controller)

    def _startup_sequence(self) -> None:
        """Handle startup sequence: recovery check, then welcome dialog."""
        # First check for recovery files
        recovery_handled = self._check_recovery_files()

        # Then show welcome dialog if enabled and no recovery was handled
        if not recovery_handled:
            self._show_welcome_dialog()
        # Deferred so it runs after the modal Welcome dialog is gone and the
        # event queue has drained — a bar shown behind a modal dialog is unseen.
        QTimer.singleShot(0, self._check_overdue_tasks)

    def _check_overdue_tasks(self) -> None:
        """Show (or hide) the overdue-MANUAL-task reminder bar (US-C2).

        Scoped to manual tasks deliberately: auto-generated tasks depend on the
        scene + an async weather fetch that aren't guaranteed ready this early.
        Uses a persistent, dismissible bar rather than a status-bar message —
        the latter is invisible behind the modal Welcome dialog and is easily
        clobbered by other status writes (see §11.4). Gated by a Preferences
        toggle (default ON). Idempotent: safe to call from multiple deferred
        startup/open paths.
        """
        from open_garden_planner.app.settings import get_settings
        from open_garden_planner.core.sim_clock import plan_day_of

        if not get_settings().notify_overdue_tasks_on_startup:
            self._task_reminder_bar.hide()
            return
        # The bar counts the same plan-day overdue tasks the Tasks tab buckets
        # (#859), not the wall date's.
        today_iso = plan_day_of(self.canvas_scene).isoformat()
        states = self._project_manager.task_states
        overdue = 0
        for tid, raw in self._project_manager.manual_tasks.items():
            due = raw.get("date", "")
            if not due or due >= today_iso:
                continue
            st = states.get(tid, {})
            if st.get("status") in ("done", "dismissed"):
                continue
            snooze = st.get("snooze_until")
            if snooze and snooze >= today_iso:
                continue
            overdue += 1
        # show_reminder() hides the bar when the count is 0.
        self._task_reminder_bar.show_reminder(overdue)

    def _show_welcome_dialog(self) -> None:
        """Show the welcome dialog if enabled in settings."""
        from open_garden_planner.app.settings import get_settings
        from open_garden_planner.ui.dialogs import WelcomeDialog

        if not get_settings().show_welcome_on_startup:
            return

        dialog = WelcomeDialog(self, operation_context=self._agent_host.op_context)

        # Close the Welcome dialog when the action completed: a new plan was created,
        # or a chosen file was handed to the open handler (a later load failure is
        # reported on the main window). Cancelling the New Project dialog or the file
        # picker returns to it (#1278).
        def on_new_project() -> None:
            if self._on_new_project():
                dialog.accept()

        def on_open_project() -> None:
            if self._on_open_project():
                dialog.accept()

        # Connect signals
        dialog.new_project_requested.connect(on_new_project)
        dialog.open_project_requested.connect(on_open_project)
        dialog.recent_project_selected.connect(self._open_project_file)
        dialog.template_selected.connect(self._open_template_file)

        dialog.exec()

    def _start_update_check(self) -> None:
        """Launch the background update checker thread (installed .exe only)."""
        import sys

        if not getattr(sys, "frozen", False):
            return  # Only check for updates when running from the installed .exe

        from open_garden_planner.services.update_checker import UpdateChecker, has_package_identity

        # A Store install (MSIX, ADR-073) is updated by the Store. Its bar would
        # offer the GitHub installer: a second, unsigned copy next to the
        # packaged one, through the SmartScreen wall the Store channel avoids.
        if has_package_identity():
            return

        self._update_checker = UpdateChecker(self)
        self._update_checker.update_available.connect(self._on_update_available)
        self._update_checker.start()

    def _on_update_available(self, release: "ReleaseInfo") -> None:
        """Show the update bar if the user has not skipped this version."""
        from open_garden_planner.app.settings import get_settings

        if get_settings().skipped_version == release.tag_name:
            return
        self._update_bar.show_update(release)

    def _on_skip_version(self, tag_name: str) -> None:
        """Persist the skipped version through ``set_app_setting`` (the agent's tool runs
        the same operation, #826 group B). A tag already skipped is silent."""
        from open_garden_planner.core.operations import OperationRefused
        from open_garden_planner.ui.operations.settings import set_app_setting

        try:
            set_app_setting(self._agent_host.op_context, key="skipped_version", value=tag_name)
        except OperationRefused as refused:
            if refused.code != "unchanged":
                logger.warning("Skipping the version was refused: %s", refused.code)

    def _setup_autosave(self) -> None:
        """Set up the auto-save manager."""
        from open_garden_planner.services import AutoSaveManager

        self._autosave_manager = AutoSaveManager(self._project_manager, self)
        self._autosave_manager.set_scene(self.canvas_scene)
        self._recovery_prompt_active = False
        self._startup_recovery_handled = False
        self._recovery_prompted_paths: set[Path] = set()

        # Connect dirty state changes
        self._project_manager.dirty_changed.connect(self._autosave_manager.set_dirty)

        # Connect project path changes
        self._project_manager.project_changed.connect(self._on_project_changed_for_autosave)

        # Connect auto-save events for status bar feedback
        self._autosave_manager.autosave_performed.connect(self._on_autosave_performed)
        self._autosave_manager.autosave_failed.connect(self._on_autosave_failed)

        # Start auto-save
        self._autosave_manager.start()

    def _on_project_changed_for_autosave(self, path: str | None) -> None:
        """Handle project path change for auto-save manager.

        Args:
            path: New project file path or None
        """
        self._autosave_manager.set_project_path(Path(path) if path else None)

    def _on_autosave_performed(self, _path: str) -> None:
        """Handle successful auto-save.

        Args:
            _path: Path where auto-save was written (unused)
        """
        self.statusBar().showMessage(self.tr("Auto-saved"), 2000)

    def _on_autosave_failed(self, error: str) -> None:
        """Handle failed auto-save.

        Args:
            error: Error message
        """
        logger.error("Auto-save failed: %s", error)
        self.statusBar().showMessage(self.tr("Auto-save failed: {error}").format(error=error), 5000)

    def _check_recovery_files(self) -> bool:
        """Check for recovery files on startup and offer to restore.

        Returns:
            True if user chose to recover a file, False otherwise
        """
        from open_garden_planner.services import AutoSaveManager

        # A command-line open can show a modal recovery question before the
        # delayed startup callback fires. Do not nest another prompt/Welcome.
        if self._recovery_prompt_active or self._startup_recovery_handled:
            return True
        recovery_files = AutoSaveManager.find_recovery_files()
        for autosave_path, metadata in recovery_files:
            if self._offer_recovery(autosave_path, metadata):
                # Never replace recovered work with another candidate without
                # a save/discard decision. Others remain available on disk.
                return True
        return False

    def _offer_recovery(self, autosave_path: Path, metadata: dict[str, Any]) -> bool:
        """Offer one recovery; True means the normal open must not continue."""
        from open_garden_planner.services import AutoSaveManager

        if self._recovery_prompt_active:
            return True
        key = autosave_path.resolve()
        if key in self._recovery_prompted_paths:
            return False
        self._recovery_prompted_paths.add(key)
        self._recovery_prompt_active = True
        try:
            timestamp = metadata.get("timestamp", "unknown time")
            original_file = metadata.get("original_file")

            if original_file:
                message = self.tr(
                    "A recovery file was found from {timestamp}.\n\n"
                    "Original project: {original_file}\n\n"
                    "Would you like to recover this file?"
                ).format(timestamp=timestamp, original_file=original_file)
            else:
                message = self.tr(
                    "A recovery file for an unsaved project was found from {timestamp}.\n\n"
                    "Would you like to recover this file?"
                ).format(timestamp=timestamp)

            result = QMessageBox.question(
                self,
                self.tr("Recover Auto-Save"),
                message,
                QMessageBox.StandardButton.Yes
                | QMessageBox.StandardButton.No
                | QMessageBox.StandardButton.Discard,
                QMessageBox.StandardButton.Yes,
            )

        finally:
            self._recovery_prompt_active = False
        if result == QMessageBox.StandardButton.Yes:
            self._recovery_prompted_paths.discard(key)
            self._startup_recovery_handled = True
            self._load_recovery_file(autosave_path)
            # Also stop the original open if recovery fails: keep its backup
            # and show the recovery error, rather than silently loading old work.
            return True
        if result == QMessageBox.StandardButton.Discard:
            AutoSaveManager.delete_recovery_file(autosave_path)
        else:
            self._autosave_manager.preserve_recovery_file(autosave_path)
        return False

    def _load_recovery_file(self, recovery_path: Path) -> None:
        """Load a recovery file.

        Args:
            recovery_path: Path to the recovery file
        """
        if getattr(self, "_assistant_host", None) is not None:
            self._assistant_host.on_plan_changed()
        try:
            self._document_loading = True
            try:
                self._project_manager.load(self.canvas_scene, recovery_path)
            finally:
                self._document_loading = False
            self.canvas_view.command_manager.clear()
            self.canvas_view.fit_in_view()
            self.canvas_scene.update_dimension_lines()
            self.constraints_panel.refresh()

            # Mark as dirty since this is a recovery (not a normal saved project)
            self._project_manager.mark_dirty()

            # Reset the project path to None (since this is a recovery)
            self._project_manager._current_file = None
            self._project_manager.project_changed.emit(None)
            # After the rewire, like every document change (#795): the clock
            # re-raises a listener's error.
            self._showcase_moment.document_opened(None)
            self._apply_plan_weather()
            self._autosave_manager.adopt_recovery_file(recovery_path)

            self.statusBar().showMessage(self.tr("Recovered from auto-save. Remember to save your work!"))
            QMessageBox.information(
                self,
                self.tr("Recovery Complete"),
                self.tr(
                    "Your work has been recovered from the auto-save file.\n\n"
                    "Please save your project to a permanent location."
                ),
            )
        except Exception as e:
            QMessageBox.critical(
                self,
                self.tr("Recovery Failed"),
                self.tr("Failed to recover from auto-save:\n{error}").format(error=e),
            )

    def _update_properties_panel(self) -> None:
        """Update properties panel with current selection."""
        try:
            selected_items = self._effective_selection()
            self.properties_panel.set_selected_items(selected_items)
        except RuntimeError:
            # Canvas scene has been deleted (happens during app shutdown)
            pass

    def _update_plant_database_panel(self) -> None:
        """Update plant database panel with current selection."""
        from open_garden_planner.core.object_types import ObjectType

        try:
            selected_items = self._effective_selection()

            # Check if exactly one plant item is selected
            show_panel = False
            if len(selected_items) == 1:
                item = selected_items[0]
                if hasattr(item, "object_type") and item.object_type in (
                    ObjectType.TREE,
                    ObjectType.SHRUB,
                    ObjectType.PERENNIAL,
                ):
                    show_panel = True

            # Update content BEFORE auto-pinning so the open animation tweens to
            # the real content height (else it grows to the stale height, then
            # snaps when the clamp releases — US-226). The bar is hidden entirely
            # when no plant is selected (no empty placeholder bar).
            self.plant_database_panel.set_selected_items(selected_items)
            self._sidebar_controller.set_panel_visible("plant_details", show_panel)
            self._sidebar_controller.set_selection_pinned("plant_details", show_panel)
        except RuntimeError:
            # Scene has been deleted, ignore
            pass

    def _update_companion_panel(self) -> None:
        """Update the companion planting panel for the current plant selection (US-10.3)."""
        try:
            selected_items = self._effective_selection()
            show_panel = False
            plant_item = None
            if len(selected_items) == 1 and self._is_canvas_plant(selected_items[0]):
                plant_item = selected_items[0]
                show_panel = bool(self._companion_species_name(plant_item))

            # Content before pin so the open animation tweens to the real height;
            # the bar is hidden when there is no companion data to show.
            self.companion_panel.update_for_plant(plant_item)
            show_panel = show_panel or bool(getattr(self.canvas_scene, "_guild_diagnostics", [])) or any(
                isinstance(getattr(item, "metadata", {}).get("guild"), dict) for item in self.canvas_scene.items())
            self._sidebar_controller.set_panel_visible("companion", show_panel)
            self._sidebar_controller.set_selection_pinned("companion", show_panel)
        except RuntimeError:
            pass

    def _update_crop_rotation_panel(self) -> None:
        """Update the crop rotation panel for the current bed selection (US-10.6)."""
        try:
            selected_items = self._effective_selection()
            show_panel = False
            bed_item = None
            area_id = None
            if len(selected_items) == 1:
                item = selected_items[0]
                if self._is_bed_item(item):
                    bed_item = item
                    area_id = str(item.item_id)
                    show_panel = True

            # Content before pin so the open animation tweens to the real height;
            # the bar is hidden when no bed is selected.
            self.crop_rotation_panel.update_for_bed(bed_item, area_id)
            self._sidebar_controller.set_panel_visible("crop_rotation", show_panel)
            self._sidebar_controller.set_selection_pinned("crop_rotation", show_panel)
        except RuntimeError:
            pass

    @staticmethod
    def _is_bed_item(item: object) -> bool:
        """Check if a canvas item is a bed/area suitable for crop rotation.

        The rule lives with the crop-rotation operations (#821), so the panel, the bed
        indicators and the agent's ``set_planting_records`` can never disagree.
        """
        from open_garden_planner.ui.operations.plan_data import is_crop_rotation_bed

        return is_crop_rotation_bed(item)

    def _on_companion_highlight_species(self, species: str) -> None:
        """Select canvas plants matching *species* when user clicks a companion entry.

        Selection is deferred via QTimer to avoid conflicts with the list widget's
        itemClicked processing (which triggers selectionChanged → panel clear mid-click).
        """
        def _do_select() -> None:
            self._tab_widget.setCurrentIndex(0)
            self.canvas_scene.clearSelection()
            matched: list = []
            for item in self.canvas_scene.items():
                if not self._is_canvas_plant(item):
                    continue
                item_species = self._companion_species_name(item)
                if item_species and self._companion_service.resolve_name(item_species) == self._companion_service.resolve_name(species):
                    item.setSelected(True)
                    matched.append(item)
            # Scroll canvas to the first matched item so the user can see it
            if matched:
                self.canvas_view.ensureVisible(matched[0])

        QTimer.singleShot(0, _do_select)

    # Slot methods for menu actions

    def _exec_canvas_size_dialog(self, dialog: Any) -> bool:
        """Run a canvas-size dialog with a display-only live preview (#1315).

        The dialog's ``dimensions_changed`` feeds ``CanvasScene.preview_canvas_size``
        while it is open. The preview is always cleared before this returns, so the
        caller commits (or refuses) against the untouched committed plan state.
        """
        dimensions_changed = getattr(dialog, "dimensions_changed", None)
        preview = self.canvas_scene.preview_canvas_size
        if dimensions_changed is not None:
            dimensions_changed.connect(preview)
        try:
            return bool(dialog.exec())
        finally:
            if dimensions_changed is not None:
                with contextlib.suppress(TypeError, RuntimeError):
                    dimensions_changed.disconnect(preview)
            self.canvas_scene.clear_canvas_preview()

    def _on_new_project(self) -> bool:
        """Handle New Project action; True when a new plan was created (#1278)."""
        if not self._confirm_discard_changes():
            return False

        from open_garden_planner.ui.dialogs import NewProjectDialog

        dialog = NewProjectDialog(self)
        # Pre-fill with current canvas dimensions
        dialog.set_dimensions_cm(
            self.canvas_scene.width_cm,
            self.canvas_scene.height_cm
        )

        if not self._exec_canvas_size_dialog(dialog):
            return False
        # User clicked OK: the same operation the agent's new_plan runs. The
        # unsaved-changes question was asked above, so the answer is force.
        from open_garden_planner.ui.operations.files import new_plan

        try:
            new_plan(
                self._agent_host.op_context,
                width_cm=dialog.width_cm,
                height_cm=dialog.height_cm,
                force=True,
                garden_year=dialog.garden_year,
            )
        except ValueError as error:  # an OperationRefused, or a plain check's ValueError
            from open_garden_planner.core.tools.refusal_messages import message_for
            from open_garden_planner.ui.operations.files import refusal_messages

            QMessageBox.critical(
                self, self.tr("Error"), message_for(refusal_messages(), error)
            )
            return False
        return True

    def _new_project_document(
        self,
        *,
        width_cm: float,
        height_cm: float,
        garden_year: int | None = None,
    ) -> None:
        """Replace the open document with a fresh, empty plan.

        THE one new-document path (issue #365). ``_on_new_project`` and the
        agent's ``new_plan`` tool both call this, so there is no second
        implementation to drift — the same discipline
        ``ui/canvas/geometry_apply.py`` applies to resize/rotate.

        Extractable out of the menu slot because the slot's only extra job is
        the modal dialog: asking the user for dimensions. An agent cannot
        raise a modal, so it supplies the same three values directly and the
        caller is responsible for the unsaved-changes guard (the GUI's
        ``_confirm_discard_changes``, the agent's ``force`` flag).

        Deliberately NOT an undo step: a new document resets the undo stack
        (see ``CommandManager.clear``, which does not emit ``stack_changed`` so
        the new plan starts clean and not dirty), exactly as the GUI path did.
        """
        if getattr(self, "_assistant_host", None) is not None:
            self._assistant_host.on_plan_changed()
        # Reset constraints and dimension lines BEFORE scene.clear() to
        # avoid RuntimeError from accessing deleted C++ graphics objects
        self.canvas_scene.reset_constraints()

        # Clear existing objects from scene. CanvasScene.clear() also
        # drops _compare_items so no dangling wrapper can outlive this
        # call (#337).
        self.canvas_scene.clear()

        # Resize the canvas
        self.canvas_scene.resize_canvas(width_cm, height_cm)
        # The old plan's ruler guides belong to the old plan (#833).
        self.canvas_scene.set_guide_lines([])

        # Reset layers to default
        from open_garden_planner.models.layer import create_default_layers
        self.canvas_scene.set_layers(create_default_layers())
        self.layers_panel.set_layers(self.canvas_scene.layers)

        # Fit the new canvas in view
        self.canvas_view.fit_in_view()

        if hasattr(self, 'calendar_view') and self.calendar_view is not None:
            self.calendar_view.clear_frost_alerts()

        # Clear undo history and reset project state
        self.canvas_view.command_manager.clear()
        self.constraints_panel.refresh()
        self._document_loading = True
        try:
            self._project_manager.new_project()
        finally:
            self._document_loading = False

        # Apply optional garden year chosen in dialog
        if garden_year is not None:
            self._project_manager.set_season(garden_year)

        # Clear any existing auto-save
        self._autosave_manager.clear_autosave()
        self._autosave_manager.set_project_path(None)

        # Reset compare overlay UI state (US-10.7) — items already
        # dropped by scene.clear() above.
        self._compare_overlay_action.setEnabled(False)
        self._compare_overlay_action.setChecked(False)

        # A fresh project has no overdue tasks — clear any stale reminder.
        self._task_reminder_bar.hide()

        # Update status bar
        width_m = width_cm / 100.0
        height_m = height_cm / 100.0
        status_bar = self.statusBar()
        if status_bar:
            status_bar.showMessage(
                self.tr("New project created: {width} x {height}").format(
                    width=length_text(width_m * 100), height=length_text(height_m * 100)
                )
            )

        # Last, after the document is rewired (#795): the clock re-raises a
        # listener's error, and nothing above may be skipped by it.
        self._showcase_moment.document_opened(None)
        # A new untitled plan has no weather of its own: keep Today's live forecast
        # (session-only), while resetting any previous plan's concrete weather to clear
        # so the 3D view and project_manager.plan_weather never disagree (#944).
        self._apply_plan_weather(reset_session=False)

    def _on_ground_context(self, position: QPoint) -> None:
        menu = QMenu(self)
        menu.addAction(self._surroundings_action)
        menu.exec(position)
        menu.deleteLater()

    def _on_surroundings(self) -> None:
        from open_garden_planner.ui.dialogs.surroundings_dialog import SurroundingsDialog
        from open_garden_planner.ui.operations.plan_setup import set_surroundings

        dialog = SurroundingsDialog(self.canvas_scene.surroundings, self)
        if dialog.exec():
            self._run_plan_setup(
                set_surroundings, kind=dialog.surface.currentData(), elevation_cm=dialog.elevation_cm
            )

    def _on_canvas_size(self) -> None:
        """Handle Canvas Size action — resize the current canvas."""
        from open_garden_planner.ui.dialogs import NewProjectDialog

        dialog = NewProjectDialog(self, canvas_size_only=True)
        dialog.setWindowTitle(self.tr("Canvas Size"))
        dialog.set_dimensions_cm(
            self.canvas_scene.width_cm,
            self.canvas_scene.height_cm,
        )

        if self._exec_canvas_size_dialog(dialog):
            from open_garden_planner.ui.operations.plan_setup import set_canvas_size

            width_cm = dialog.width_cm
            height_cm = dialog.height_cm
            # One undo step; the plan counts as changed (#833). The dialog's own
            # limits stay; the operation checks the shared canvas limits.
            if not self._run_plan_setup(
                set_canvas_size, width_cm=width_cm, height_cm=height_cm
            ):
                return
            self.canvas_view.fit_in_view()

            width_m = width_cm / 100.0
            height_m = height_cm / 100.0
            status_bar = self.statusBar()
            if status_bar:
                status_bar.showMessage(
                    self.tr("Canvas resized to {width} x {height}").format(
                        width=length_text(width_m * 100), height=length_text(height_m * 100)
                    )
                )

    def _file_refusal_text(self, refused: OperationRefused) -> str:
        """The translated text of a File-menu operation's refusal (never the agent's
        English sentence, which names tools)."""
        from open_garden_planner.core.tools.refusal_messages import message_for
        from open_garden_planner.ui.operations.files import refusal_messages

        messages = dict(refusal_messages())
        messages.update({
            "invalid_path": self.tr("The file name or path is not valid"),
            "network_path": self.tr("Paths on other computers are not accepted"),
            "not_a_library": self.tr(
                "The file is not an Open Garden Planner library (.ogplib)"
            ),
            "library_too_large": self.tr("The library file is too large to import"),
            "library_unsupported_version": self.tr(
                "The library file was created by a newer version of Open Garden Planner"
            ),
            "library_invalid": self.tr(
                "The library file is damaged or contains invalid data"
            ),
            "write_failed": self.tr("The file could not be written"),
        })
        return message_for(messages, refused)

    def _run_plan_setup(self, operation: Any, **params: Any) -> bool:
        """Run a plan-setup operation for a dialog's answer (#833); ``True`` when it ran.

        A request that changes nothing is silent (the dialog was confirmed with the old
        values). Any other refusal is shown in the status bar, in the user's language;
        the plan is untouched then.
        """
        from open_garden_planner.core.operations import OperationRefused
        from open_garden_planner.core.tools.refusal_messages import message_for
        from open_garden_planner.ui.operations.plan_setup import refusal_messages

        try:
            operation(self._agent_host.op_context, **params)
        except OperationRefused as refused:
            status = self.statusBar()
            if refused.code != "unchanged" and status is not None:
                status.showMessage(message_for(refusal_messages(), refused), 6000)
            return False
        return True

    def _default_dialog_dir(self) -> Path:
        """Resolve the directory file dialogs should open in (issue #199).

        Delegates to the shared chokepoint, anchoring on the currently open
        project's folder when there is one. Never resolves to the install
        directory, where user files get wiped on upgrade.
        """
        return default_dialog_dir(self._project_manager.current_file)

    def _default_save_path(self, filename: str) -> str:
        """Build a full default path (dir + filename) for a save dialog."""
        return default_save_path(filename, self._project_manager.current_file)

    def _on_open_project(self) -> bool:
        """Handle Open Project action; True when the picker chose a file (#1278)."""
        if not self._confirm_discard_changes():
            return False

        file_path, _ = QFileDialog.getOpenFileName(
            self,
            self.tr("Open Project"),
            str(self._default_dialog_dir()),
            self.tr("Open Garden Planner (*.ogp);;All Files (*)"),
        )
        if not file_path:
            return False
        self._open_project_file(file_path)
        return True

    def _open_project_file(self, file_path: str) -> None:
        """Open a project file, reporting any failure in a modal dialog.

        The GUI's entry point (File > Open, the Recent-files menu, the Welcome
        dialog). The actual work is in :meth:`_load_project_file`, which RAISES
        — an agent caller must never have a modal ``QMessageBox`` appear on its
        behalf, so the dialog belongs in this wrapper and not in the shared path
        (issue #365).

        Args:
            file_path: Path to the project file to open
        """
        from open_garden_planner.core.operations import OperationRefused
        from open_garden_planner.ui.operations.files import open_plan

        try:
            from open_garden_planner.services import AutoSaveManager

            recovery = AutoSaveManager.find_recovery_for_project(Path(file_path))
            if recovery is not None and self._offer_recovery(*recovery):
                return
            # The operation the agent's open_plan runs (#826 group B). Every caller
            # asked about unsaved changes first (or opened from a clean start), so the
            # answer is force; the dialog offered All Files, so any suffix opens.
            open_plan(self._agent_host.op_context, file_path=file_path, force=True,
                      any_suffix=True)
        except OperationRefused as refused:
            QMessageBox.critical(self, self.tr("Error"), self.tr("Failed to open file:\n{error}").format(
                error=self._file_refusal_text(refused)))
        except Exception as e:
            QMessageBox.critical(self, self.tr("Error"), self.tr("Failed to open file:\n{error}").format(error=self._plan_error_message(e)))

    @staticmethod
    def _image_error_text(error: Exception) -> str:
        """The image item's own (already translated) reason an image could not be loaded;
        the chained cause of an ``unreadable_image`` refusal."""
        return str(error)

    def _plan_error_message(self, error: Exception, *, for_save: bool = False) -> str:
        from open_garden_planner.core.plan_io import PlanValidationError
        if for_save and isinstance(error, OSError):
            return self.tr(
                "Could not write to this location. Check that the folder is writable.\n\nDetails: {error}"
            ).format(error=str(error))
        if not isinstance(error, PlanValidationError):
            return str(error)
        messages = {
            "finite": self.tr("The plan contains an invalid or non-finite number at {field}."),
            "canvas": self.tr("The canvas dimension at {field} must be between 50 and 100000 cm."),
            "positive": self.tr("The plan value at {field} must be positive."),
            "transform": self.tr("The plan uses an unsupported group transform at {field}."),
        }
        return messages[error.category].format(field=error.field)

    def _load_project_file(self, file_path: str, *, as_template: bool = False) -> None:
        """THE one open-a-plan path: load and rewire the UI, or raise.

        Shared by ``_open_project_file`` (the GUI, which catches and shows a
        dialog) and the agent's ``open_plan`` (issue #365, which lets the
        exception reach the tool's error path). One implementation, so the two
        surfaces cannot drift.

        That is also why the #337 recovery lives HERE and not in the GUI
        wrapper: a load failure can leave the compare-overlay action state stale
        relative to the scene (``ProjectManager._deserialize_to_scene`` clears
        the overlay *before* the calls that can throw), and the agent's caller
        has no wrapper to do it. A recovery that only the GUI ran would have
        been a #337-class bug waiting on the caller the extraction created.
        """
        if getattr(self, "_assistant_host", None) is not None:
            self._assistant_host.on_plan_changed()
        self._document_loading = True
        try:
            # #865: a shipped example opened by its path is a COPY, exactly as the
            # gallery opens it. Otherwise Save writes into the install tree and the
            # PDF cover shows the file stem instead of the example's name.
            from open_garden_planner.core.templates import is_bundled_example

            if not as_template and is_bundled_example(Path(file_path)):
                as_template = True
            if as_template:
                self._project_manager.load(self.canvas_scene, Path(file_path), as_template=True)
            else:
                self._project_manager.load(self.canvas_scene, Path(file_path))
        except Exception:
            self._reset_compare_overlay_after_failed_load()
            if hasattr(self, "_update_window_title"):
                self._update_window_title()
            raise
        finally:
            self._document_loading = False

        if hasattr(self, 'calendar_view') and self.calendar_view is not None:
            self.calendar_view.clear_frost_alerts()

        # Clear any existing auto-save only after the new project loads successfully (AUD-040, TD-017)
        self._autosave_manager.clear_autosave()
        self.canvas_view.command_manager.clear()
        self.canvas_view.fit_in_view()
        self.layers_panel.set_layers(self.canvas_scene.layers)
        self.canvas_scene.update_dimension_lines()
        self.constraints_panel.refresh()
        skipped = self._project_manager.last_load_skipped_items_count
        skipped_tours = self._project_manager.last_load_skipped_tours_count
        if skipped > 0 or skipped_tours > 0:
            # What was skipped is gone with the next save: say so, for both kinds (#737).
            warnings = []
            if skipped > 0:
                warnings.append(self.tr(
                    "Warning: {count} unrecognized item(s) could not be loaded and were skipped."
                ).format(count=skipped))
            if skipped_tours > 0:
                warnings.append(self.tr(
                    "Warning: {count} camera tour(s) could not be read and were skipped."
                ).format(count=skipped_tours))
            self.statusBar().showMessage(" ".join(warnings), 8000)
        else:
            # A copy has no file; the bundled source's path inside the app tells a
            # reader nothing, its name does (#795).
            self.statusBar().showMessage(
                self.tr("Opened as an untitled copy: {name}").format(
                    name=self._project_manager.display_name)
                if as_template else self.tr("Opened: {name}").format(
                    name=Path(file_path).name))
        # Load compare overlay if previous seasons are linked (US-10.7)
        self._load_compare_overlay_from_previous_season()
        self.tasks_view.refresh()
        # Deferred: when opened from the modal Welcome dialog, a bar shown
        # now would sit behind it. singleShot(0) runs after it closes.
        QTimer.singleShot(0, self._check_overdue_tasks)

        # A shipped example opens at the daytime moment its sidecar names, however
        # late the wall clock is; every other document gets the user's own reading
        # back (#795, ADR-066 addendum). Session state only: the moment is never
        # saved. LAST, after the document is rewired: the clock re-raises a
        # listener's error (ADR-053), and nothing above may be skipped by it.
        from open_garden_planner.core.camera_tours import opening_side
        from open_garden_planner.core.templates import example_showcase_moment

        moment = example_showcase_moment(Path(file_path)) if as_template else None
        # ... and its 3D view opens on the side its stored orbit starts from (#940)
        self._workspace.set_opening_side(
            opening_side(self._project_manager.camera_tours) if moment is not None else None)
        self._showcase_moment.document_opened(moment)
        self._apply_plan_weather()

    def _apply_plan_weather(self, *, reset_session: bool = True) -> None:
        """Open the window in the weather the document carries (#944), clear included.

        The weather is now the plan's, not the session's: a bundled example opens in the
        sky it was built for, and a snowy example followed by a clear one does not leave
        snow on the second. A NEW untitled plan has no weather of its own: it preserves
        Today's live forecast (session-only, never stored in a plan) while resetting any
        concrete plan weather from the previous document to clear so the view and
        ``project_manager.plan_weather`` never disagree.
        """
        from open_garden_planner.core.scene3d.weather import TODAY

        weather = self._project_manager.plan_weather
        if (
            not reset_session
            and weather == "clear"
            and self._workspace.living.weather_choice == TODAY
        ):
            return
        # Not through set_3d_weather: the document's own weather is shown, not chosen.
        self._workspace.living.set_weather(weather)

    def _reset_compare_overlay_after_failed_load(self) -> None:
        """#337: a failed load can leave the compare-overlay action state
        disagreeing with the scene — the overlay is cleared early in
        deserialization, so anything that throws after that point leaves the
        action still enabled over an empty overlay. Reset rather than risk it.
        Shared by both callers of the one open path."""
        self._compare_overlay_action.setEnabled(False)
        self._compare_overlay_action.setChecked(False)
        self.canvas_scene.clear_compare_overlay()

    def _populate_recent_menu(self) -> None:
        """Populate the Open Recent submenu with recent files."""
        from open_garden_planner.app.settings import get_settings

        self._recent_menu.clear()

        recent_files = get_settings().recent_files
        if not recent_files:
            no_recent = bind_action(
                self.tr("No recent projects"), parent=self,
                view_only="a disabled note that the recent list is empty",
            )
            no_recent.setEnabled(False)
            self._recent_menu.addAction(no_recent)
            return

        for file_path in recent_files:
            path = Path(file_path)
            if path.exists():
                action = bind_action(
                    path.stem, op="open_plan", parent=self,
                    triggered=lambda _checked, fp=str(path): self._on_open_recent_file(fp),
                )
                action.setToolTip(str(path))
                action.setData(str(path))
                self._recent_menu.addAction(action)
            else:
                # Show missing files with indicator (grayed out)
                action = bind_action(
                    self.tr("{name} (not found)").format(name=path.stem), parent=self,
                    view_only="a disabled note that a recent file is gone",
                )
                action.setToolTip(self.tr("File not found: {path}").format(path=path))
                action.setEnabled(False)
                self._recent_menu.addAction(action)

        self._recent_menu.addSeparator()

        # Clear recent files action
        clear_action = bind_action(
            self.tr("Clear Recent Projects"), op="clear_recent_plans", parent=self,
            triggered=self._on_clear_recent_files,
        )
        self._recent_menu.addAction(clear_action)

    def _on_open_recent_file(self, file_path: str) -> None:
        """Handle opening a recent file.

        Args:
            file_path: Path to the file to open
        """
        if not self._confirm_discard_changes():
            return
        self._open_project_file(file_path)

    def _on_clear_recent_files(self) -> None:
        """Handle clearing recent files list."""
        from open_garden_planner.ui.operations.files import clear_recent_plans

        # An empty list is refused: the menu then held only its note, nothing to clear.
        with contextlib.suppress(ValueError):
            clear_recent_plans(self._agent_host.op_context)
        self.statusBar().showMessage(self.tr("Recent projects list cleared"), 2000)

    def _on_save(self) -> None:
        """Handle Save action."""
        if self._project_manager.current_file:
            self._save_to_file(self._project_manager.current_file)
        else:
            self._on_save_as()

    def _open_template_file(self, file_path: str) -> None:
        """Gallery and file picker share the normal atomic document replacement."""
        if not self._confirm_discard_changes():
            return
        from open_garden_planner.core.operations import OperationRefused
        from open_garden_planner.ui.operations.files import new_plan_from_template

        try:
            # The question was asked above; its answer is force (the same operation as
            # the agent's new_plan_from_template).
            new_plan_from_template(self._agent_host.op_context, file_path=file_path, force=True)
        except OperationRefused as refused:
            from open_garden_planner.core.tools.refusal_messages import message_for
            from open_garden_planner.ui.operations.files import refusal_messages

            # A plan that could not be read keeps its own translated explanation.
            cause = refused.__cause__
            shown = (
                self._plan_error_message(cause)
                if refused.code == "not_a_plan" and isinstance(cause, Exception)
                else message_for(refusal_messages(), refused)
            )
            QMessageBox.critical(self, self.tr("Error"),
                                 self.tr("Failed to open file:\n{error}").format(error=shown))
        except Exception as error:
            QMessageBox.critical(self, self.tr("Error"),
                                 self.tr("Failed to open file:\n{error}").format(
                                     error=self._plan_error_message(error)))

    def _on_new_from_example(self) -> None:
        from PyQt6.QtWidgets import QDialog, QVBoxLayout

        from open_garden_planner.ui.widgets.template_gallery import TemplateGallery

        dialog = QDialog(self)
        dialog.setWindowTitle(self.tr("Examples & templates"))
        dialog.resize(720, 520)
        layout = QVBoxLayout(dialog)
        gallery = TemplateGallery(dialog)
        layout.addWidget(gallery)
        selected: list[str] = []
        gallery.template_selected.connect(selected.append)
        gallery.template_selected.connect(dialog.accept)
        if dialog.exec() and selected:
            self._open_template_file(selected[0])

    def _on_new_from_template(self) -> None:
        from open_garden_planner.services.example_library import templates_dialog_dir

        try:
            start_dir = templates_dialog_dir()
        except OSError as error:
            QMessageBox.critical(
                self, self.tr("Error"),
                self.tr("Failed to open file:\n{error}").format(
                    error=self._plan_error_message(error)
                ),
            )
            return
        path, _ = QFileDialog.getOpenFileName(
            self, self.tr("New from template..."), str(start_dir),
            self.tr("Open Garden Planner (*.ogp);;All Files (*)"),
        )
        if path:
            self._open_template_file(path)

    def _on_save_template(self) -> None:
        from open_garden_planner.services.example_library import ensure_user_templates_dir

        explanation = self.tr(
            "Templates remove location, journal notes and pins, harvest and pest logs, soil tests, "
            "season links and year, crop history, seed inventory, propagation overrides, manual "
            "tasks and task states, shopping data and amendment preferences, background images, "
            "photos and absolute paths. Geometry, species, layers, guilds, constraints and "
            "succession plans stay. Review names and free-form text before sharing."
        )
        if QMessageBox.question(self, self.tr("Save as template..."), explanation,
                                QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Cancel,
                                QMessageBox.StandardButton.Cancel) != QMessageBox.StandardButton.Save:
            return
        try:
            templates_dir = ensure_user_templates_dir()
        except OSError as error:
            QMessageBox.critical(
                self, self.tr("Error"),
                self.tr("Failed to save file:\n{error}").format(
                    error=self._plan_error_message(error, for_save=True)
                ),
            )
            return
        path, _ = QFileDialog.getSaveFileName(
            self, self.tr("Save as template..."),
            str(templates_dir / (self._project_manager.project_name + ".ogp")),
            self.tr("Open Garden Planner (*.ogp);;All Files (*)"),
        )
        if path:
            from open_garden_planner.core.operations import OperationRefused
            from open_garden_planner.core.tools.refusal_messages import message_for
            from open_garden_planner.ui.operations.files import (
                refusal_messages,
                save_plan_as_template,
            )

            try:
                save_plan_as_template(self._agent_host.op_context, file_path=path)
            except OperationRefused as refused:
                # A failed write keeps the plan error's own translated explanation.
                cause = refused.__cause__
                shown = (
                    self._plan_error_message(cause, for_save=True)
                    if refused.code == "write_failed" and isinstance(cause, Exception)
                    else message_for(refusal_messages(), refused)
                )
                QMessageBox.critical(self, self.tr("Error"),
                                     self.tr("Failed to save file:\n{error}").format(error=shown))
            except Exception as error:  # never out of a Qt slot (the target check reads the disk)
                QMessageBox.critical(self, self.tr("Error"),
                                     self.tr("Failed to save file:\n{error}").format(
                                         error=self._plan_error_message(error, for_save=True)))

    def _on_export_library(self) -> None:
        """File > Export library...: write the whole user library as one .ogplib (#767)."""
        from open_garden_planner.ui.operations.libraries import (
            LIBRARY_DEFAULT_EXPORT_FILENAME,
            export_library,
        )

        target, _ = QFileDialog.getSaveFileName(
            self,
            self.tr("Export library..."),
            self._default_save_path(LIBRARY_DEFAULT_EXPORT_FILENAME),
            self.tr("Open Garden Planner library (*.ogplib);;All Files (*)"),
        )
        if not target:
            return
        try:
            result = export_library(self._agent_host.op_context, file_path=target)
        except OperationRefused as refused:
            cause = refused.__cause__
            shown = (
                self._plan_error_message(cause, for_save=True)
                if refused.code == "write_failed" and isinstance(cause, Exception)
                else self._file_refusal_text(refused)
            )
            QMessageBox.critical(
                self, self.tr("Error"),
                self.tr("Failed to save file:\n{error}").format(error=shown),
            )
            return
        except Exception as error:
            QMessageBox.critical(
                self, self.tr("Error"),
                self.tr("Failed to save file:\n{error}").format(
                    error=self._plan_error_message(error, for_save=True)
                ),
            )
            return
        self.statusBar().showMessage(
            self.tr("Library exported: {path}").format(path=result["file_path"]), 5000
        )

    def _on_import_library(self) -> None:
        """File > Import library...: merge a .ogplib archive and show its summary (#767)."""
        from open_garden_planner.services.library_transfer import STORE_KEYS
        from open_garden_planner.ui.operations.libraries import import_library

        target, _ = QFileDialog.getOpenFileName(
            self,
            self.tr("Import library..."),
            str(self._default_dialog_dir()),
            self.tr("Open Garden Planner library (*.ogplib);;All Files (*)"),
        )
        if not target:
            return
        try:
            result = import_library(self._agent_host.op_context, file_path=target)
        except OperationRefused as refused:
            cause = refused.__cause__
            if refused.code == "write_failed" and isinstance(cause, Exception):
                QMessageBox.critical(
                    self, self.tr("Error"),
                    self.tr("Failed to save file:\n{error}").format(
                        error=self._plan_error_message(cause, for_save=True)
                    ),
                )
            else:
                QMessageBox.critical(
                    self, self.tr("Error"),
                    self.tr("Failed to import library:\n{error}").format(
                        error=self._file_refusal_text(refused)
                    ),
                )
            return
        except Exception as error:
            QMessageBox.critical(
                self, self.tr("Error"),
                self.tr("Failed to import library:\n{error}").format(
                    error=self._plan_error_message(error)
                ),
            )
            return
        store_labels = {
            "custom_plants": self.tr("Custom plants"),
            "seed_inventory": self.tr("Seed inventory"),
            "companion_rules": self.tr("Companion rules"),
            "guild_templates": self.tr("Guild templates"),
            "plan_templates": self.tr("Plan templates"),
            "plant_lists": self.tr("Plant lists"),
        }
        lines = [
            self.tr("Library imported from {name}.").format(
                name=Path(result["file_path"]).name
            )
        ]
        for key in STORE_KEYS:
            lines.append(
                self.tr("{store}: {added} added, {skipped} skipped").format(
                    store=store_labels[key],
                    added=result["added"][key],
                    skipped=result["skipped"][key],
                )
            )
        QMessageBox.information(self, self.tr("Library Import"), "\n".join(lines))
        self.statusBar().showMessage(
            self.tr("Library imported: {added} added, {skipped} skipped").format(
                added=result["total_added"], skipped=result["total_skipped"]
            ),
            5000,
        )

    def _on_save_as(self) -> None:
        """Handle Save As action."""
        file_path, _ = QFileDialog.getSaveFileName(
            self,
            self.tr("Save Project As"),
            self._default_save_path(self._project_manager.project_name + ".ogp"),
            self.tr("Open Garden Planner (*.ogp);;All Files (*)"),
        )
        if file_path:
            self._save_to_file(Path(file_path))

    def _save_to_file(self, file_path: Path) -> None:
        """Save the project to a specific file: ``save_plan``, the operation the agent's
        tool runs (#826 group B). It prunes orphan shopping-list prices first (#178) and
        ends a bundled example's showcase."""
        from open_garden_planner.core.operations import OperationRefused
        from open_garden_planner.ui.operations.files import save_plan

        self._save_ended_showcase = False
        try:
            save_plan(self._agent_host.op_context, file_path=str(file_path))
        except OperationRefused as refused:
            cause = refused.__cause__
            shown = (
                self._plan_error_message(cause, for_save=True)
                if refused.code == "write_failed" and isinstance(cause, Exception)
                else self._file_refusal_text(refused)
            )
            QMessageBox.critical(self, self.tr("Error"), self.tr("Failed to save file:\n{error}").format(
                error=shown))
            return
        except Exception as e:
            QMessageBox.critical(self, self.tr("Error"), self.tr("Failed to save file:\n{error}").format(error=self._plan_error_message(e, for_save=True)))
            return
        # Clear the auto-save file since we've saved manually
        self._autosave_manager.clear_autosave()
        if not self._save_ended_showcase:
            self.statusBar().showMessage(self.tr("Saved: {path}").format(path=file_path))

    def _end_showcase_after_save(self, file_path: Path) -> bool:
        """A saved example copy is the user's plan: its showcase ends (#795).

        THE one place a save ends a showcase: File > Save / Save As and the
        agent's ``save_plan`` both call it once the file is written. The clock
        returns to the reading the user had before the example and the status
        bar says so; from here on the plan follows the user's clock like any
        plan of theirs (ADR-066 addendum, decision 2). Returns whether a
        showcase ended. An autosave and a template export do not come here:
        neither makes the open document the user's file.
        """
        # Read by _save_to_file: the operation calls this, and its "Saved" text
        # would otherwise replace the one below.
        self._save_ended_showcase = False
        if not self._showcase_moment.copy_saved():
            return False
        self._save_ended_showcase = True
        self._show_status_message(self.tr(
            "Saved: {path}. The plan now follows your own date and time, "
            "no longer the example's.").format(path=file_path))
        return True

    def _on_export_png(self) -> None:
        """Handle Export as PNG action."""
        from open_garden_planner.ui.dialogs.export_dialog import ExportPngDialog

        # Show export dialog
        dialog = ExportPngDialog(
            self.canvas_scene.width_cm,
            self.canvas_scene.height_cm,
            self,
        )

        if dialog.exec() != ExportPngDialog.DialogCode.Accepted:
            return

        # Get file path
        default_name = self._default_save_path(self._project_manager.project_name + ".png")
        file_path, _ = QFileDialog.getSaveFileName(
            self,
            self.tr("Export as PNG"),
            default_name,
            self.tr("PNG Image (*.png);;All Files (*)"),
        )

        if not file_path:
            return

        # Ensure .png extension
        file_path = Path(file_path)
        if file_path.suffix.lower() != ".png":
            file_path = file_path.with_suffix(".png")

        from open_garden_planner.ui.operations.files import export_png

        try:
            result = self._sun_export_gate.run_gui(lambda: export_png(
                self._agent_host.op_context,
                file_path=str(file_path),
                dpi=dialog.selected_dpi,
                output_width_cm=dialog.selected_output_width_cm,
            ))
            self.statusBar().showMessage(
                self.tr("Exported: {path}").format(path=result["file_path"])
            )
        except ExportCanceled:
            return
        except OperationRefused as refused:
            QMessageBox.critical(
                self, self.tr("Export Error"), self.tr("Failed to export PNG:\n{error}").format(
                    error=self._file_refusal_text(refused)
                )
            )
        except Exception as e:
            QMessageBox.critical(self, self.tr("Export Error"), self.tr("Failed to export PNG:\n{error}").format(error=e))

    def _on_export_svg(self) -> None:
        """Handle Export as SVG action."""
        # Get file path
        default_name = self._default_save_path(self._project_manager.project_name + ".svg")
        file_path, _ = QFileDialog.getSaveFileName(
            self,
            self.tr("Export as SVG"),
            default_name,
            self.tr("SVG Vector (*.svg);;All Files (*)"),
        )

        if not file_path:
            return

        # Ensure .svg extension
        file_path = Path(file_path)
        if file_path.suffix.lower() != ".svg":
            file_path = file_path.with_suffix(".svg")

        from open_garden_planner.ui.operations.files import export_svg

        try:
            result = self._sun_export_gate.run_gui(lambda: export_svg(
                self._agent_host.op_context,
                file_path=str(file_path),
                output_width_cm=ExportService.PAPER_A4_LANDSCAPE_WIDTH_CM,
            ))
            self.statusBar().showMessage(
                self.tr("Exported: {path}").format(path=result["file_path"])
            )
        except ExportCanceled:
            return
        except OperationRefused as refused:
            QMessageBox.critical(
                self, self.tr("Export Error"), self.tr("Failed to export SVG:\n{error}").format(
                    error=self._file_refusal_text(refused)
                )
            )
        except Exception as e:
            QMessageBox.critical(self, self.tr("Export Error"), self.tr("Failed to export SVG:\n{error}").format(error=e))

    def _on_export_plant_csv(self) -> None:
        """Handle Export Plant List as CSV action."""
        # Get file path
        default_name = self._default_save_path(self._project_manager.project_name + "_plants.csv")
        file_path, _ = QFileDialog.getSaveFileName(
            self,
            self.tr("Export Plant List as CSV"),
            default_name,
            self.tr("CSV Spreadsheet (*.csv);;All Files (*)"),
        )

        if not file_path:
            return

        # Ensure .csv extension
        file_path = Path(file_path)
        if file_path.suffix.lower() != ".csv":
            file_path = file_path.with_suffix(".csv")

        from open_garden_planner.ui.operations.files import export_csv

        try:
            written = export_csv(
                self._agent_host.op_context, kind="plant_list", file_path=str(file_path)
            )
            count = written["row_count"]
            written_path = Path(written["file_path"])
            if count == 0:
                QMessageBox.information(
                    self,
                    self.tr("No Plants Found"),
                    self.tr("No plants found in the project. The CSV file will be empty."),
                )
            self.statusBar().showMessage(
                self.tr("Exported {count} plant(s) to: {path}").format(count=count, path=written_path)
            )
        except OperationRefused as refused:
            QMessageBox.critical(
                self,
                self.tr("Export Error"),
                self.tr("Failed to export plant list:\n{error}").format(
                    error=self._file_refusal_text(refused)
                ),
            )
        except Exception as e:
            QMessageBox.critical(
                self, self.tr("Export Error"), self.tr("Failed to export plant list:\n{error}").format(error=e)
            )

    def _on_print(self) -> None:
        """Handle Print action - show options dialog then print preview."""
        from open_garden_planner.ui.dialogs import GardenPrintManager, PrintOptionsDialog

        # Show options dialog
        options = PrintOptionsDialog(
            self.canvas_scene.width_cm,
            self.canvas_scene.height_cm,
            grid_visible=self.canvas_view.grid_visible,
            labels_visible=self.canvas_scene.labels_enabled,
            parent=self,
        )

        if options.exec() != PrintOptionsDialog.DialogCode.Accepted:
            return

        try:
            with self._sun_export_gate.gui_session() as validate_snapshot:
                print_mgr = GardenPrintManager(
                    self.canvas_scene,
                    project_name=self._project_manager.display_name,
                    snapshot_validator=validate_snapshot,
                    grid_size_cm=self.canvas_view.grid_size,
                )
                print_mgr.configure(
                    scale_denominator=options.scale_denominator,
                    include_grid=options.include_grid,
                    include_labels=options.include_labels,
                    include_legend=options.include_legend,
                )
                # The animation lease lasts until preview/printing closes.
                print_mgr.print_preview(parent=self)
        except ExportCanceled:
            return
        except Exception as error:
            QMessageBox.critical(self, self.tr("Print Error"),
                                 self.tr("Failed to print:\n{error}").format(error=error))

    def _on_import_dxf(self) -> None:
        """Handle Import DXF action."""
        from open_garden_planner.core.operations import OperationRefused
        from open_garden_planner.core.tools.refusal_messages import message_for
        from open_garden_planner.ui.dialogs.dxf_import_dialog import DxfImportDialog
        from open_garden_planner.ui.operations.files import import_dxf, refusal_messages

        file_path, _ = QFileDialog.getOpenFileName(
            self,
            self.tr("Import DXF"),
            str(self._default_dialog_dir()),
            self.tr("DXF Files (*.dxf);;All Files (*)"),
        )
        if not file_path:
            return

        dialog = DxfImportDialog(file_path, parent=self)
        if dialog.exec() != DxfImportDialog.DialogCode.Accepted:
            return

        try:
            result = import_dxf(
                self._agent_host.op_context,
                file_path=file_path,
                scale_factor=dialog.scale_factor,
                layers=dialog.selected_layers,
            )
        except OperationRefused as refused:
            if refused.code in ("nothing_importable", "no_layers_selected"):
                QMessageBox.information(
                    self,
                    self.tr("Nothing Imported"),
                    self.tr("No supported entities found in the selected layers."),
                )
                return
            QMessageBox.critical(
                self, self.tr("Import Error"), self.tr("Failed to import DXF:\n{error}").format(
                    error=message_for(refusal_messages(), refused)
                )
            )
            return
        except Exception as error:  # never out of a Qt slot (the import reads the disk)
            QMessageBox.critical(
                self, self.tr("Import Error"), self.tr("Failed to import DXF:\n{error}").format(
                    error=error
                )
            )
            return

        msg = self.tr("Imported {n} item(s) from DXF.").format(n=result["created_count"])
        if result["skipped_count"]:
            types = ", ".join(result["skipped_types"])
            msg += " " + self.tr("Skipped {k} unsupported entity/entities ({types}).").format(
                k=result["skipped_count"], types=types
            )
        self.statusBar().showMessage(msg)

    def _on_export_dxf(self) -> None:
        """Handle Export as DXF action."""
        from open_garden_planner.ui.operations.files import export_dxf

        default_name = self._default_save_path(self._project_manager.project_name + ".dxf")
        file_path, _ = QFileDialog.getSaveFileName(
            self,
            self.tr("Export as DXF"),
            default_name,
            self.tr("DXF Files (*.dxf);;All Files (*)"),
        )
        if not file_path:
            return

        file_path_obj = Path(file_path)
        if file_path_obj.suffix.lower() != ".dxf":
            file_path_obj = file_path_obj.with_suffix(".dxf")

        try:
            written = export_dxf(self._agent_host.op_context, file_path=str(file_path_obj))
            self.statusBar().showMessage(
                self.tr("Exported: {path}").format(path=written["file_path"])
            )
        except OperationRefused as refused:
            QMessageBox.critical(
                self,
                self.tr("Export Error"),
                self.tr("Failed to export DXF:\n{error}").format(
                    error=self._file_refusal_text(refused)
                ),
            )
        except Exception as e:
            QMessageBox.critical(
                self, self.tr("Export Error"), self.tr("Failed to export DXF:\n{error}").format(error=e)
            )

    def _on_export_pdf_report(self) -> None:
        """Handle Export PDF Report action."""
        from PyQt6.QtWidgets import QProgressDialog

        from open_garden_planner.ui.dialogs.pdf_report_dialog import PdfReportDialog
        from open_garden_planner.ui.operations.files import export_pdf

        dialog = PdfReportDialog(
            project_name=self._project_manager.display_name,
            parent=self,
        )
        if dialog.exec() != PdfReportDialog.DialogCode.Accepted:
            return

        default_name = self._default_save_path(self._project_manager.project_name + ".pdf")
        file_path, _ = QFileDialog.getSaveFileName(
            self,
            self.tr("Export PDF Report"),
            default_name,
            self.tr("PDF Files (*.pdf);;All Files (*)"),
        )
        if not file_path:
            return

        file_path_obj = Path(file_path)
        if file_path_obj.suffix.lower() != ".pdf":
            file_path_obj = file_path_obj.with_suffix(".pdf")

        def generate() -> dict[str, Any]:
            # Construct only after readiness: QProgressDialog can retain its
            # constructor's delayed-show timer even after changing its duration.
            progress = QProgressDialog(
                self.tr("Generating PDF…"), self.tr("Cancel"), 0, 100, self
            )
            progress.setWindowModality(Qt.WindowModality.WindowModal)
            progress.setMinimumDuration(500)
            def on_progress(current: int, total: int) -> None:
                if total > 0:
                    progress.setValue(int(current / total * 100))
            try:
                # The same operation the agent's export_pdf runs; the dialog's
                # answers are its options, the progress bar its callback.
                written = export_pdf(
                    self._agent_host.op_context,
                    file_path=str(file_path_obj),
                    paper_size=dialog.paper_size,
                    orientation=dialog.orientation,
                    include_cover=dialog.include_cover,
                    include_overview=dialog.include_overview,
                    include_bed_details=dialog.include_bed_details,
                    include_plant_list=dialog.include_plant_list,
                    include_garden_notes=dialog.include_garden_notes,
                    include_harvest_summary=dialog.include_harvest_summary,
                    include_legend=dialog.include_legend,
                    author=dialog.author,
                    project_name=dialog.project_name,
                    progress_callback=on_progress,
                )
                progress.setValue(100)
                return written
            finally:
                progress.close()
                progress.deleteLater()

        try:
            written = self._sun_export_gate.run_gui(generate)
            self.statusBar().showMessage(
                self.tr("Exported: {path}").format(path=written["file_path"])
            )
        except ExportCanceled:
            return
        except OperationRefused as refused:
            QMessageBox.critical(
                self,
                self.tr("Export Error"),
                self.tr("Failed to export PDF report:\n{error}").format(
                    error=self._file_refusal_text(refused)
                ),
            )
        except Exception as e:
            QMessageBox.critical(
                self,
                self.tr("Export Error"),
                self.tr("Failed to export PDF report:\n{error}").format(error=e),
            )

    def _flush_pending_panel_edits(self) -> None:
        """Capture active editors before persistence or a document boundary."""
        self.properties_panel.flush_pending_edits()
        self.plant_database_panel.flush_pending_edits()
        self.canvas_view.finish_annotation_edits()

    def _confirm_discard_changes(self) -> bool:
        """Ask user to save if there are unsaved changes.

        Returns:
            True if it's OK to proceed (saved or discarded), False to cancel.
        """
        self._flush_pending_panel_edits()
        if not self._project_manager.is_dirty:
            return True

        result = QMessageBox.question(
            self,
            self.tr("Unsaved Changes"),
            self.tr("Do you want to save changes before proceeding?"),
            QMessageBox.StandardButton.Save
            | QMessageBox.StandardButton.Discard
            | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Save,
        )

        if result == QMessageBox.StandardButton.Save:
            self._on_save()
            return not self._project_manager.is_dirty  # True if save succeeded
        return result == QMessageBox.StandardButton.Discard

    def _update_window_title(self, _: object = None) -> None:
        """Update the window title with project name and dirty indicator."""
        name = self._project_manager.project_name
        dirty = "*" if self._project_manager.is_dirty else ""
        self.setWindowTitle(f"{name}{dirty} - Open Garden Planner")

    def closeEvent(self, event: QCloseEvent) -> None:
        """Handle window close - prompt to save if dirty."""
        if self._active_satellite_picker is not None:
            self._app_close_pending = True
            self._active_satellite_picker.close()
            event.ignore()
            return
        if self._confirm_discard_changes():
            for timer_name in ("_initial_fit_timer", "_preview_fit_timer"):
                timer = getattr(self, timer_name, None)
                if timer is not None:
                    timer.stop()
            # Stop the Garden Assistant worker and the Agent API server while
            # the scene/bridge still exist (assistant first; it owns a separate
            # bridge so shutting down never aborts the external server).
            if getattr(self, "_assistant_host", None) is not None:
                self._assistant_host.shutdown()
            self._stop_agent_api()
            # Join a running heatmap worker — a QThread destroyed while
            # running aborts the process (the #230 class).
            self._live_sun_map.shutdown()
            self._sun_heatmap.shutdown()
            # Cancel and detach in-flight update checker — a QThread destroyed
            # while running aborts the process (#480).
            if getattr(self, "_update_checker", None) is not None:
                self._update_checker.shutdown()
                self._update_checker = None
            # Shut down calendar background workers and services (#483).
            if getattr(self, "calendar_view", None) is not None and hasattr(self.calendar_view, "shutdown"):
                self.calendar_view.shutdown()
            if getattr(self, "_forecast_holder", None) is not None:
                self._forecast_holder.shutdown()
            # Shut down panel/widget background workers (thumbnail fetch, update
            # download) before deferred-delete teardown destroys their parent
            # widgets while a QThread is still running (#1072, PF-LIF-12).
            if getattr(self, "plant_database_panel", None) is not None and hasattr(
                self.plant_database_panel, "shutdown"
            ):
                self.plant_database_panel.shutdown()
            if getattr(self, "_update_bar", None) is not None and hasattr(
                self._update_bar, "shutdown"
            ):
                self._update_bar.shutdown()
            # The 3D workspace (L1.3): stop its pipeline and close its engine
            # host while this window still exists — and clear a pending start
            # marker, because a clean close is not a crash (ADR-060).
            self._workspace.shutdown()
            # Persist window/splitter/panel state before tearing down.
            self._save_ui_state()
            # Stop auto-save timer
            self._autosave_manager.stop()
            # Clear auto-save file (user chose to save or discard)
            self._autosave_manager.clear_autosave()
            self._app_close_pending = False
            event.accept()
        else:
            self._app_close_pending = False
            event.ignore()

    def _restore_ui_state(self) -> None:
        """Restore persisted window geometry and the main splitter sizes.

        Sets ``self._geometry_restored`` so the caller can decide whether to
        fall back to ``showMaximized()`` on a fresh install. Per-panel state is
        deliberately NOT restored — the sidebar accordion always starts fully
        collapsed every session (US-226, ADR-030).
        """
        # These toolbars are not movable: their topology belongs to the app.
        # Replaying a pre-F4 row can squeeze the permanent Plan & Sun strip
        # beside the tools. Keep window geometry and splitter preferences,
        # while retaining the toolbar rows built by _setup_central_widget.
        self._geometry_restored = self._ui_state.restore_geometry(
            self, restore_window_state=False)
        self._ui_state.restore_splitter("main", self._main_splitter)
        self._enforce_toolbar_visibility()
        if self._geometry_restored:
            self._toolbar_rows.fit()
            self._sun_toolbar.reflow()

    def _enforce_toolbar_visibility(self) -> None:
        """Toolbar visibility is owned by the app, never by the restored state.

        ``QMainWindow.restoreState()`` replays whatever visibility a past
        session happened to save. That is wrong in both directions here:

        * The three core toolbars are not optional chrome — a user left
          without the drawing tools, across restarts, has no way back now
          that the built-in toolbar context menu is suppressed
          (``createPopupMenu``). Force them on, which also heals any state
          already saved with one of them hidden.
        * Plan & Sun is permanent. Only the soil-overlay toolbar follows
          a runtime-only feature that always starts OFF (#286).
        """
        for toolbar in (
            self.main_toolbar,
            self.constraint_toolbar,
            self.category_toolbar,
        ):
            toolbar.setVisible(True)
        self._sun_toolbar.setVisible(True)
        self._sun_controller.set_enabled(True)
        self.canvas_scene.set_shadows_enabled(True)
        self.soil_overlay_toolbar.setVisible(False)

    def createPopupMenu(self) -> QMenu | None:
        """Suppress QMainWindow's built-in toolbar context menu.

        It offers a checkbox per toolbar, so a stray right-click could hide
        the drawing tools — persistently, since the layout is saved on exit
        (#283) — and the only way back was that same easily-missed menu.
        None of this app's toolbars are user-optional: the three core ones are
        always on, Plan & Sun is permanent, and the soil overlay follows its View
        menu action.
        """
        return None

    def _save_ui_state(self) -> None:
        """Persist current window geometry and the main splitter sizes.

        Pin/peek state is intentionally not persisted (US-226, ADR-030).
        """
        self._ui_state.save_geometry(self)
        self._ui_state.save_splitter("main", self._main_splitter)

    def _on_undo(self) -> None:
        """Handle Undo action: the undo operation the agent's undo tool runs (#826)."""
        from open_garden_planner.core.commands import UndoRefused
        from open_garden_planner.ui.operations.history import undo

        cmd_mgr = self.canvas_view.command_manager
        if cmd_mgr.can_undo:
            desc = cmd_mgr.undo_description
            try:
                undo(self._agent_host.op_context)
            except UndoRefused:
                # A refused undo (e.g. the custom plant library cannot be written) leaves
                # the command on the stack; tell the user instead of crashing. Any other
                # error is a bug and must surface, not read as "nothing changed".
                self._show_status_message(
                    self.tr("Undo refused: {desc} could not be reverted. Nothing changed.").format(
                        desc=desc
                    )
                )
                return
            self._show_status_message(self.tr("Undo: {desc}").format(desc=desc))
        else:
            self._show_status_message(self.tr("Nothing to undo"))

    def _on_redo(self) -> None:
        """Handle Redo action: the redo operation the agent's redo tool runs (#826)."""
        from open_garden_planner.core.commands import UndoRefused
        from open_garden_planner.ui.operations.history import redo

        cmd_mgr = self.canvas_view.command_manager
        if cmd_mgr.can_redo:
            desc = cmd_mgr.redo_description
            try:
                redo(self._agent_host.op_context)
            except UndoRefused:
                # The step stays redoable (see _on_undo); say so instead of crashing.
                self._show_status_message(
                    self.tr("Redo refused: {desc} could not be applied. Nothing changed.").format(
                        desc=desc
                    )
                )
                return
            self._show_status_message(self.tr("Redo: {desc}").format(desc=desc))
        else:
            self._show_status_message(self.tr("Nothing to redo"))

    def _on_copy(self) -> None:
        """Handle Copy action."""
        self.canvas_view.copy_selected()

    def _on_cut(self) -> None:
        """Handle Cut action."""
        self.canvas_view.cut_selected()

    def _on_paste(self) -> None:
        """Handle Paste action."""
        self.canvas_view.paste()

    def _on_duplicate(self) -> None:
        """Handle Duplicate action."""
        self.canvas_view.duplicate_selected()

    def _on_select_all(self) -> None:
        """Handle Select All action."""
        try:
            end_drill_down = getattr(
                self.canvas_view, "end_group_drill_down", None
            )
            if callable(end_drill_down):
                end_drill_down()
            for item in self.canvas_scene.items():
                # Only select items that are selectable (not background, grid, etc.)
                if item.flags() & item.GraphicsItemFlag.ItemIsSelectable:
                    item.setSelected(True)
            count = len(self._effective_selection())
            self.statusBar().showMessage(self.tr("Selected {count} object(s)").format(count=count))
        except RuntimeError:
            pass

    def _update_autosave_menu_state(self) -> None:
        """Update auto-save menu state from settings."""
        from open_garden_planner.app.settings import get_settings

        settings = get_settings()

        # Update enabled checkbox
        self._autosave_action.setChecked(settings.autosave_enabled)

        # Update interval radio buttons
        current_interval = settings.autosave_interval_minutes
        for action in self._autosave_interval_actions:
            action.setChecked(action.data() == current_interval)

    def _on_toggle_autosave(self, enabled: bool) -> None:
        """Handle toggle auto-save action.

        Args:
            enabled: Whether auto-save should be enabled
        """
        self._run_set_app_setting("autosave_enabled", bool(enabled))
        if enabled:
            self.statusBar().showMessage(self.tr("Auto-save enabled"), 2000)
        else:
            self.statusBar().showMessage(self.tr("Auto-save disabled"), 2000)

    def _on_set_autosave_interval(self, minutes: int) -> None:
        """Handle setting auto-save interval.

        Args:
            minutes: Interval in minutes
        """
        # The operation stores the interval, restarts the timer and re-ticks the menu.
        self._run_set_app_setting("autosave_interval_minutes", int(minutes))

        self.statusBar().showMessage(
            self.tr("Auto-save interval set to {n} minute(s)").format(n=minutes),
            2000,
        )

    def _on_sun_sim_datetime(self, dt) -> None:
        """The toolbar's date/time edit: write the one sim clock (L1.0).

        The toolbar hands over its NAIVE wall reading, which the clock stores
        unchanged, so the plan date is the picker's date by construction (an
        instant could land on another day inside a spring-forward gap that
        straddles midnight — ADR-053). An aware ``dt`` is taken as an instant.
        Everything else follows from the clock: the overlay re-solves on its
        own subscription, ``_on_sim_date_changed`` handles a new plan date and
        ``_on_sim_instant_changed`` every change."""
        self._sim_clock.set_datetime(dt)

    def _tour_clock_hold(self) -> "WorkspaceCaptureCoordinator":
        """The camera tours' hold of the clock: who moves it for a recording and
        puts the owner's reading back (``core.showcase_moment.InnerClockHold``).

        The one way this window reaches it — the showcase re-bases it when the
        document changes (#795), the date handler asks it whose date the clock
        shows (#738). By name, not through ``getattr``: a renamed attribute is
        an error at the first document, not a tour that silently puts an
        example's moment onto the user's plan.
        """
        return self._workspace.capture

    def _on_workspace_mode_changed(self, mode: Any) -> None:
        """Skip 2D shadow polygon solves while in pure 3D mode without the 2D shadow drape (#996)."""
        from open_garden_planner.ui.view3d.workspace import WorkspaceMode

        self._sun_controller.set_canvas_shown(mode is not WorkspaceMode.VIEW3D)

    def _on_sun_animation_toggled(self, active: bool) -> None:
        """Hold 3D quality and defer heavy 2D diagnostic sweeps during toolbar playback (#996)."""
        self.canvas_scene.is_animating_timeline = bool(active)
        self._workspace.set_playback_active(bool(active))
        if not active and getattr(self, "_date_diagnostics_deferred", False):
            self._date_diagnostics_deferred = False
            self._flush_sim_date_surfaces()

    def _flush_sim_date_surfaces(self) -> None:
        self._update_companion_highlights()
        self._update_spacing_overlaps()
        self.canvas_view.refresh_soil_mismatches()
        self.calendar_view.schedule_refresh()
        self.tasks_view.schedule_refresh()
        self._refresh_succession_indicators()

    def _on_sim_date_changed(self, _day: "datetime.date") -> None:
        """A new plan DATE — never a time-of-day change (the clock's L1.0 gate).

        Presence and 2D diagnostics refresh here. LiveSunMap schedules exposure
        from the updated scene; the Quick 3D controller owns its throttled date
        subscription. A time-only change follows the instant channel instead.
        """
        self.canvas_scene.refresh_timeline()
        if self._sun_toolbar.animation_active:
            self._date_diagnostics_deferred = True
        else:
            self._date_diagnostics_deferred = False
            self._flush_sim_date_surfaces()
        # The Plant Details age/growth readouts and Properties panel height/diameter
        # follow the plan's day (#859, #1309); both are passive views.
        self.plant_database_panel.refresh_plan_date()
        self.properties_panel.refresh_plan_date()
        # A tour moves the clock for its frames and puts the owner's moment back. The
        # heatmap the owner computed is the heatmap for that restored date, so the
        # frames must not throw it away (#738).
        tour_moves_the_clock = self._tour_clock_hold().owner_plan_date() is not None
        # A direct controller computation has no live refresh intent.
        if (not tour_moves_the_clock and not self._live_sun_map.enabled
                and self._sun_heatmap.computed_day != _day):
            self._sun_heatmap.clear()
            self._sun_toolbar.set_heatmap_active(False)

    def _on_sim_instant_changed(self, change: "SimChange") -> None:
        """Any new sim instant: the toolbar shows it (silently — no write-back
        echo). The 3D light follows on the 3D view's own subscription."""
        self._sun_toolbar.set_datetime_local(change.current.wall)

    def _on_sun_map_shown(self, shown_map: object) -> None:
        """The hours-of-sun map appeared, changed or went away (its controller's
        ``computed``): the canvas shows the map's key while one is shown, and
        the time-of-day shadow overlay is painted only while none is (#794)."""
        self._sun_controller.set_map_shown(shown_map is not None)
        self.canvas_view.set_sun_legend(self._sun_heatmap.legend_key())

    def _on_sun_state_changed(self, state: str) -> None:
        """Surface the simulation's empty states as a toolbar hint."""
        from open_garden_planner.ui.canvas.sun_shadow_controller import (
            STATE_NIGHT,
            STATE_NO_LOCATION,
        )

        if state == STATE_NO_LOCATION:
            self._set_sun_hint(
                self.tr("Set garden location first: File → Set Garden Location…")
            )
        elif state == STATE_NIGHT:
            self._set_sun_hint(
                self.tr("Night — the sun is below the horizon")
            )
        else:
            self._set_sun_hint("")

    def _set_sun_hint(self, text: str) -> None:
        """Show/clear the sun-sim hint on the STATUS BAR (empty text hides it).

        Deliberately not a sun-toolbar widget: a variable-width label in the
        toolbar's flow reflowed Qt's overflow popup and bumped the Animate
        button to another row when the night text toggled on/off (2026-07).
        """
        self._sun_hint_label.setText(text)
        self._sun_hint_label.setVisible(bool(text))

    def _on_location_changed_for_sun(self, _location: object) -> None:
        """Location edits re-solve the sun position immediately (no debounce).

        A new plan or a loaded file also arrives here (#945): the clock reads
        the wall time it already shows in the new plan's zone, so the toolbar
        and a tour stay on the garden's local time, and the Today button and
        the month range follow the garden's date.
        """
        location = self._project_manager.location or {}
        self._sim_clock.set_timezone(
            plan_timezone(location), notify=not self._document_loading
        )
        self._sun_toolbar.set_location_available(plan_place(location) is not None)
        self._sun_toolbar.refresh()
        self._sun_controller.recompute_now()

    # ── 3D view (US-E6) ──────────────────────────────────────────

    def _on_show_3d_view(self) -> None:
        """View → "3D View": the workspace's 3D pane (Phase 17 L1.9).

        From Plan mode it switches to Split — the plan stays on screen and the 3D
        view appears beside it, where the old viewer window used to open. In 3D or
        Split mode the 3D view is already showing and nothing changes. The
        workspace lives in the Garden Plan tab (#539): select it first, so the
        entry shows the 3D view from any dashboard tab instead of switching a
        hidden workspace.
        """
        from open_garden_planner.core.operations import OperationRefused
        from open_garden_planner.ui.view3d.workspace import WorkspaceMode

        mode = self._workspace.mode
        target = WorkspaceMode.SPLIT if mode is WorkspaceMode.PLAN else mode
        # the operation also brings the Garden Plan tab to the front (the agent's
        # set_workspace_mode runs the same body, #835); a refusal: already showing
        try:
            self._agent_host.run_operation("set_workspace_mode", mode=target.value)
        except OperationRefused as refused:
            if refused.code == "recording":   # a tour records: point at its notice
                self._workspace.point_at_recording()

    def _init_scale_bar_from_settings(self) -> None:
        """Initialize scale bar state from persisted settings."""
        from open_garden_planner.app.settings import get_settings

        enabled = get_settings().show_scale_bar
        self._scale_bar_action.setChecked(enabled)
        self.canvas_view.set_scale_bar_visible(enabled)

    def _init_touch_gestures_from_settings(self) -> None:
        """Apply the saved touch-gesture preference to the canvas (#321)."""
        from open_garden_planner.app.settings import get_settings

        self.canvas_view.set_touch_gestures_enabled(
            get_settings().touch_gestures_enabled
        )

    def _on_toggle_scale_bar(self, checked: bool) -> None:
        """Handle toggle scale bar action."""
        self._run_set_app_setting("show_scale_bar", bool(checked))

    def _init_labels_from_settings(self) -> None:
        """Initialize labels state from persisted settings."""
        from open_garden_planner.app.settings import get_settings

        enabled = get_settings().show_labels
        self._labels_action.setChecked(enabled)
        self.canvas_scene.set_labels_visible(enabled)

    def _on_toggle_labels(self, checked: bool) -> None:
        """Handle toggle labels action."""
        self._run_set_app_setting("show_labels", bool(checked))

    def _init_constraints_from_settings(self) -> None:
        """Initialize constraints visibility from persisted settings."""
        from open_garden_planner.app.settings import get_settings

        enabled = get_settings().show_constraints
        self._constraints_action.setChecked(enabled)
        self.canvas_view.set_constraints_visible(enabled)

    def _on_toggle_constraints(self, checked: bool) -> None:
        """Handle toggle constraints action."""
        self._run_set_app_setting("show_constraints", bool(checked))

    def _run_set_app_setting(self, key: str, value: object) -> bool:
        """Run the ``set_app_setting`` operation for a menu entry (#824).

        The operation stores the setting and makes it take effect; the menu ticks are
        brought in line either way. A request that changes nothing (the entry's tick
        was the only thing that moved) is silent; any other refusal is logged and never
        raised, because an exception escaping a Qt slot aborts the app.

        Returns:
            True when the setting changed.
        """
        from open_garden_planner.core.operations import OperationRefused
        from open_garden_planner.ui.operations.settings import set_app_setting

        try:
            set_app_setting(self._agent_host.op_context, key=key, value=value)
        except OperationRefused as refused:
            if refused.code != "unchanged":
                logger.warning("Setting %s not changed: %s", key, refused)
            self._view_controls.sync_menu_ticks()
            return False
        return True

    def _run_set_view_state(self, **changes: Any) -> bool:
        """Run the ``set_view_state`` operation for a menu entry (#824); True when it ran.

        A refusal is logged and the ticks are put back in line with the live state.
        """
        from open_garden_planner.core.operations import OperationRefused
        from open_garden_planner.ui.operations.view_state import set_view_state

        try:
            set_view_state(self._agent_host.op_context, **changes)
        except OperationRefused as refused:
            logger.warning("View state %s not changed: %s", sorted(changes), refused)
            self._view_controls.sync_menu_ticks()
            return False
        return True

    def _on_toggle_construction(self, checked: bool) -> None:
        """Handle toggle construction geometry visibility action."""
        self._run_set_view_state(construction=bool(checked))

    def _on_toggle_guides(self, checked: bool) -> None:
        """Handle toggle guide lines and rulers visibility action."""
        self._run_set_view_state(guides=bool(checked))

    def _on_toggle_companion_warnings(self, checked: bool) -> None:
        """Handle toggle companion planting warnings."""
        self._run_set_view_state(companion_warnings=bool(checked))

    def _init_spacing_circles_from_settings(self) -> None:
        """Initialize spacing circles state from persisted settings."""
        from open_garden_planner.app.settings import get_settings

        enabled = get_settings().show_spacing_circles
        self._spacing_circles_action.setChecked(enabled)
        self.canvas_scene.set_spacing_circles_visible(enabled)
        self._spacing_circles_enabled = enabled
        if enabled:
            self._update_spacing_overlaps()

    def _on_toggle_spacing_circles(self, checked: bool) -> None:
        """Handle toggle spacing circles action."""
        self._run_set_app_setting("show_spacing_circles", bool(checked))

    def _on_toggle_minimap(self, checked: bool) -> None:
        """Handle toggle minimap action."""
        self._run_set_view_state(minimap=bool(checked))

    def _setup_soil_overlay_toolbar(self) -> None:
        """Build the parameter-picker toolbar for the soil overlay (US-12.10b).

        The toolbar is visible only while the overlay is active so it doesn't
        clutter the UI for users who don't track soil tests.
        """
        self.soil_overlay_toolbar = QToolBar(self.tr("Soil Overlay"), self)
        self.soil_overlay_toolbar.setObjectName("soil_overlay_toolbar")
        self.soil_overlay_toolbar.setMovable(False)
        self.soil_overlay_toolbar.addWidget(self._make_icon_label("soil_overlay", size=16, tooltip=self.tr("Soil Health Overlay")))
        self.soil_overlay_toolbar.addWidget(QLabel(self.tr("Soil parameter:") + " "))
        self._soil_param_combo = QComboBox(self.soil_overlay_toolbar)
        # (display label, parameter key) — labels translated via self.tr.
        for key, label in (
            (PARAM_OVERALL, self.tr("Overall")),
            (PARAM_PH, self.tr("pH")),
            (PARAM_N, self.tr("Nitrogen (N)")),
            (PARAM_P, self.tr("Phosphorus (P)")),
            (PARAM_K, self.tr("Potassium (K)")),
        ):
            self._soil_param_combo.addItem(label, key)
        bind_signal(
            self._soil_param_combo.currentIndexChanged,
            self._on_soil_overlay_param_changed,
            op="set_view_state",
        )
        self.soil_overlay_toolbar.addWidget(self._soil_param_combo)
        # The key to the tints, beside the picker: there while the overlay is (#796).
        self._soil_overlay_legend = SoilOverlayLegend(self.soil_overlay_toolbar)
        self.soil_overlay_toolbar.addWidget(self._soil_overlay_legend)
        self.addToolBar(self.soil_overlay_toolbar)
        self.soil_overlay_toolbar.setVisible(False)
        # It shares the tools' row while there is room for it and its legend.
        self._toolbar_rows.append(self.soil_overlay_toolbar)

    def _on_toggle_soil_overlay(self, checked: bool) -> None:
        """Show/hide the soil-health overlay and its parameter toolbar."""
        self._run_set_view_state(soil_overlay=bool(checked))

    def _on_soil_overlay_param_changed(self, index: int) -> None:
        """Forward combo changes to the canvas view."""
        key = self._soil_param_combo.itemData(index)
        if isinstance(key, str) and key in ALL_PARAMS:
            self._run_set_view_state(soil_parameter=key)

    def _on_toggle_find_replace(self) -> None:
        """Toggle Find & Replace panel visibility."""
        self._find_panel.refresh_combos()
        self._find_panel.setVisible(not self._find_panel.isVisible())
        if self._find_panel.isVisible():
            self._find_panel.activateWindow()
            self._find_panel.raise_()

    def _on_scene_changed_for_companion(self) -> None:
        """Debounce companion highlight refresh when scene items move."""
        # Guarded: the scene can emit `changed` during teardown after the timer's
        # C++ object is gone — an unguarded slot RuntimeError aborts the interpreter
        # (matches _on_scene_changed_for_plant_search).
        with contextlib.suppress(RuntimeError):
            self._companion_update_timer.start()

    @staticmethod
    def _companion_species_name(item: object) -> str:
        """Return the best available species name for companion lookup.

        Plants placed via gallery set ``item.plant_species`` (the SVG key).
        Plants assigned via plant-search store full data in
        ``item.metadata["plant_species"]`` as a dict with ``common_name`` /
        ``scientific_name``.  We try the metadata dict first (more precise),
        then fall back to the SVG key.
        """
        meta = getattr(item, 'metadata', {}) or {}
        species_data = meta.get("plant_species") if isinstance(meta, dict) else None
        if isinstance(species_data, dict):
            name = species_data.get("common_name") or species_data.get("scientific_name") or ""
            if name:
                return name
        return getattr(item, 'plant_species', '') or ''

    @staticmethod
    def _is_canvas_plant(item: object) -> bool:
        """Return True if *item* is a plant-type canvas item."""
        return (
            hasattr(item, 'plant_species')
            and is_plant_type(getattr(item, 'object_type', None))
        )

    def _clear_companion_highlights(self) -> None:
        """Remove all companion highlight rings and warning badges from canvas items."""
        for item in self.canvas_scene.items():
            if hasattr(item, 'set_companion_highlight'):
                item.set_companion_highlight(None)
            if hasattr(item, 'set_antagonist_warning'):
                item.set_antagonist_warning(False)

    def _update_companion_highlights(self) -> None:
        """Refresh companion planting highlight rings and permanent warning badges.

        Must be idempotent -- driven by scene.changed via debounce; compute
        final state then set once (issue #305).
        """
        import math

        view = getattr(self, "canvas_view", None)
        if view is not None and getattr(view, "is_interacting", False):
            with contextlib.suppress(RuntimeError):
                self._companion_update_timer.start()
            return

        try:
            scene_items = self.canvas_scene.items()
        except RuntimeError:
            return  # Scene already deleted during shutdown

        # Every plant item gets a final value applied (so a plant that just
        # lost its species — e.g. ApplySpeciesCommand.undo — is cleared, not
        # left with a stale ring/badge); only named plants take part in the
        # relationship scan.
        canvas_plants = [it for it in scene_items if self._is_canvas_plant(it)]

        # Desired final state per plant, computed before any setter call so
        # each item is mutated at most once this pass.
        highlights: dict[int, str | None] = {id(it): None for it in canvas_plants}
        warnings: dict[int, bool] = {id(it): False for it in canvas_plants}

        if self._companion_warnings_enabled:
            plant_records: list[tuple[object, float, float, str]] = []
            for it in canvas_plants:
                if not self.canvas_scene.is_present(it):
                    continue
                species = self._companion_species_name(it)
                if not species:
                    continue
                center = it.mapToScene(it.rect().center())  # type: ignore[attr-defined]
                plant_records.append((it, center.x(), center.y(), species))

            by_id = {id(rec[0]): rec for rec in plant_records}
            radius = self._companion_radius_cm

            # 1. Selection-based coloured rings (beneficial / antagonistic)
            for selected_plant in self._effective_selection():
                sel_rec = by_id.get(id(selected_plant))
                if sel_rec is None:
                    continue
                _, sel_x, sel_y, sel_species = sel_rec

                for other, other_x, other_y, other_species in plant_records:
                    if other is selected_plant:
                        continue
                    if abs(sel_x - other_x) > radius or abs(sel_y - other_y) > radius:
                        continue
                    if math.hypot(sel_x - other_x, sel_y - other_y) > radius:
                        continue

                    rel = self._companion_service.get_relationship(sel_species, other_species)
                    if rel is None:
                        continue

                    # Antagonistic takes priority over beneficial when multiple plants selected
                    if rel.type == ANTAGONISTIC:
                        highlights[id(other)] = ANTAGONISTIC
                    elif rel.type == BENEFICIAL and highlights[id(other)] != ANTAGONISTIC:
                        highlights[id(other)] = BENEFICIAL

            # 2. Permanent warning badge: show on any plant that has an antagonist nearby
            for plant_a, xa, ya, species_a in plant_records:
                for plant_b, xb, yb, species_b in plant_records:
                    if plant_b is plant_a:
                        continue
                    if abs(xa - xb) > radius or abs(ya - yb) > radius:
                        continue
                    if math.hypot(xa - xb, ya - yb) > radius:
                        continue
                    rel = self._companion_service.get_relationship(species_a, species_b)
                    if rel is not None and rel.type == ANTAGONISTIC:
                        warnings[id(plant_a)] = True
                        break  # one antagonist is enough

        for plant in canvas_plants:
            plant.set_companion_highlight(highlights[id(plant)])  # type: ignore[attr-defined]
            plant.set_antagonist_warning(warnings[id(plant)])  # type: ignore[attr-defined]

    # -- Spacing circle overlap detection (US-11.2) --

    def _on_scene_changed_for_spacing(self) -> None:
        """Debounce spacing overlap refresh when scene items move."""
        with contextlib.suppress(RuntimeError):
            self._spacing_update_timer.start()

    def _clear_spacing_overlaps(self) -> None:
        """Clear all spacing overlap indicators."""
        try:
            items = self.canvas_scene.items()
        except RuntimeError:
            return
        for item in items:
            if hasattr(item, 'set_spacing_overlap'):
                item.set_spacing_overlap(None)

    def _update_spacing_overlaps(self) -> None:
        """Refresh spacing overlap status for all plants.

        Groups plants by parent bed for efficient pairwise checks.

        Must be idempotent -- driven by scene.changed via debounce; compute
        final state then set once (issue #305).
        """
        import math

        view = getattr(self, "canvas_view", None)
        if view is not None and getattr(view, "is_interacting", False):
            with contextlib.suppress(RuntimeError):
                self._spacing_update_timer.start()
            return

        # Container capacity is independent of the spacing-circle toggle, so it
        # runs first — on the same triggers (timer, selection, create/move).
        self._update_container_capacity()

        try:
            scene_items = self.canvas_scene.items()
        except RuntimeError:
            return

        all_plants = [
            it for it in scene_items
            if self._is_canvas_plant(it)
        ]

        # Desired final overlap state per plant, computed before any setter
        # call so each item is mutated at most once this pass.
        desired: dict[int, str | None] = {id(plant): None for plant in all_plants}
        # Per plant, the spacing circles of the neighbours it is too close to
        # (scene x, scene y, radius): the ring is drawn where it meets them.
        conflicts: dict[int, list[tuple[float, float, float]]] = {}

        if self._spacing_circles_enabled:
            # Group plants by parent bed
            bed_groups: dict[str, list] = {}
            orphans: list = []
            for plant in all_plants:
                if not self.canvas_scene.is_present(plant):
                    continue
                bed_id = getattr(plant, '_parent_bed_id', None)
                if bed_id is not None:
                    key = str(bed_id)
                    bed_groups.setdefault(key, []).append(plant)
                else:
                    orphans.append(plant)

            # Index every item by id once so each group can resolve its parent
            # without an O(n) scan (US-C3b: trellis groups need a 1-D distance).
            by_id: dict[str, object] = {}
            for it in scene_items:
                iid = getattr(it, "item_id", None)
                if iid is not None:
                    by_id[str(iid)] = it

            # Check overlaps within each group. A TRELLIS parent uses a 1-D
            # distance measured along its long axis (climbers are spaced along
            # the bar; their perpendicular/canvas-Y offset is placement noise
            # — US-C3b).
            from open_garden_planner.core.object_types import ObjectType

            for key, group in bed_groups.items():
                parent = by_id.get(key)
                if (
                    parent is not None
                    and getattr(parent, "object_type", None) is ObjectType.TRELLIS
                ):
                    distance = self._trellis_axis_distance_fn(parent)
                else:
                    distance = math.hypot
                self._check_spacing_group(group, distance, desired, conflicts)
            if orphans:
                self._check_spacing_group(orphans, math.hypot, desired, conflicts)

        for plant in all_plants:
            plant.set_spacing_overlap(  # type: ignore[attr-defined]
                desired[id(plant)], conflicts.get(id(plant), ())
            )

    def _trellis_axis_distance_fn(self, trellis: object):
        """Return a 1-D distance callable projecting onto the trellis long axis.

        Climbers on a trellis are spaced along its long (rotation-aware) edge;
        the perpendicular component of the separation is discarded. Returns a
        ``(dx, dy) -> float`` callable measuring ``|separation · axis_unit|`` in
        scene space. Falls back to ``math.hypot`` for a degenerate (zero-size)
        rectangle.
        """
        import math

        from PyQt6.QtCore import QPointF

        # TRELLIS is rectangle-only for app-authored files, but a hand-edited or
        # future-imported .ogp could tag a non-rect shape — degrade to 2-D rather
        # than crash the whole spacing refresh.
        if not hasattr(trellis, "rect"):
            return math.hypot
        rect = trellis.rect()
        if rect.width() >= rect.height():
            p0 = QPointF(rect.left(), rect.center().y())
            p1 = QPointF(rect.right(), rect.center().y())
        else:
            p0 = QPointF(rect.center().x(), rect.top())
            p1 = QPointF(rect.center().x(), rect.bottom())
        s0 = trellis.mapToScene(p0)  # type: ignore[attr-defined]
        s1 = trellis.mapToScene(p1)  # type: ignore[attr-defined]
        vx, vy = s1.x() - s0.x(), s1.y() - s0.y()
        mag = math.hypot(vx, vy)
        if mag == 0:
            return math.hypot
        ux, uy = vx / mag, vy / mag
        return lambda dx, dy: abs(dx * ux + dy * uy)

    def _check_spacing_group(
        self,
        plants: list,
        distance: object,
        desired: dict[int, str | None],
        conflicts: dict[int, list[tuple[float, float, float]]] | None = None,
    ) -> None:
        """Compute spacing overlap decisions within a group of sibling plants.

        Only plants with real spacing data (from database or user override)
        participate in overlap detection. Plants without data are skipped
        (left at their existing ``desired`` default, i.e. None).

        ``distance`` is a ``(dx, dy) -> float`` callable: ``math.hypot`` for the
        normal 2-D case, or a 1-D along-axis projection for a trellis group
        (US-C3b). Both have the same signature, so the loop below is identical.

        Writes results into ``desired`` (keyed by ``id(plant)``) rather than
        calling setters directly — the caller applies each plant's final
        value exactly once (issue #305). ``conflicts``, when given, collects
        per plant the spacing circle of every neighbour it is too close to.
        """
        # Filter to plants that have spacing data
        with_data = []
        radii: list[float] = []
        for p in plants:
            radius = p.effective_spacing_radius()
            if radius is not None:
                with_data.append(p)
                radii.append(radius)
        if len(with_data) < 2:
            # Single plant with data gets "ideal"
            for p in with_data:
                desired[id(p)] = "ideal"
            return

        from open_garden_planner.core.plant_sizing import (
            spacing_storey_for_item,
            spacings_conflict,
        )

        overlap_set: set[int] = set()
        # A tree and what grows under its crown share ground on purpose, so a
        # pair is compared within its storey only (core.plant_sizing, #786).
        storeys = [spacing_storey_for_item(p) for p in with_data]
        centers = [p.mapToScene(p.rect().center()) for p in with_data]

        for i, plant_a in enumerate(with_data):
            center_a = centers[i]
            ax, ay = center_a.x(), center_a.y()
            radius_a = radii[i]
            storey_a = storeys[i]

            for j in range(i + 1, len(with_data)):
                plant_b = with_data[j]
                center_b = centers[j]
                bx, by = center_b.x(), center_b.y()
                radius_b = radii[j]

                dist = distance(  # type: ignore[operator]
                    ax - bx,
                    ay - by,
                )

                if spacings_conflict(dist, radius_a, radius_b, storey_a, storeys[j]):
                    overlap_set.add(id(plant_a))
                    overlap_set.add(id(plant_b))
                    if conflicts is not None:
                        conflicts.setdefault(id(plant_a), []).append(
                            (bx, by, radius_b)
                        )
                        conflicts.setdefault(id(plant_b), []).append(
                            (ax, ay, radius_a)
                        )

        for plant in with_data:
            desired[id(plant)] = "overlap" if id(plant) in overlap_set else "ideal"

    def _update_container_capacity(self) -> None:
        """Flag containers whose plants overflow their footprint (US-C3).

        Sums each container's child plant footprints (true drawn area, not the
        spacing circle) and compares to the container footprint via
        ``container_model.is_capacity_exceeded``; sets the per-item badge state.
        """
        from open_garden_planner.core import container_model as cm
        from open_garden_planner.core.object_types import is_container_type
        from open_garden_planner.ui.canvas.items.garden_item import GardenItemMixin

        try:
            scene_items = list(self.canvas_scene.items())
        except RuntimeError:
            return

        by_id: dict[str, object] = {}
        for it in scene_items:
            iid = getattr(it, "item_id", None)
            if iid is not None:
                by_id[str(iid)] = it

        for item in scene_items:
            if not isinstance(item, GardenItemMixin):
                continue
            if not is_container_type(getattr(item, "object_type", None)):
                continue
            footprint = item._compute_area_cm2() or 0.0
            child_areas: list[float] = []
            for child_id in item.child_item_ids:
                child = by_id.get(str(child_id))
                if child is None or not self.canvas_scene.is_present(child):
                    continue
                area = child._compute_area_cm2() if hasattr(child, "_compute_area_cm2") else None
                if area:
                    child_areas.append(float(area))
            item.set_capacity_overrun(cm.is_capacity_exceeded(footprint, child_areas))

    # -- Constraints panel handlers --

    def _on_constraint_selected(self, constraint_id: object) -> None:
        """Handle constraint selected in constraints panel.

        Selects both objects involved in the constraint on the canvas.

        Args:
            constraint_id: UUID of the selected constraint
        """

        from open_garden_planner.ui.canvas.items.garden_item import GardenItemMixin

        cid = constraint_id if isinstance(constraint_id, UUID) else UUID(str(constraint_id))
        graph = self.canvas_scene.constraint_graph
        constraint = graph.constraints.get(cid)
        if constraint is None:
            return

        # Clear current selection and select both constrained objects
        self.canvas_scene.clearSelection()
        target_ids = {constraint.anchor_a.item_id, constraint.anchor_b.item_id}
        for item in self.canvas_scene.items():
            if isinstance(item, GardenItemMixin) and item.item_id in target_ids:
                item.setSelected(True)

    def _on_constraint_edit_requested(self, constraint_id: object) -> None:
        """Handle constraint double-click for distance editing.

        Args:
            constraint_id: UUID of the constraint to edit
        """

        cid = constraint_id if isinstance(constraint_id, UUID) else UUID(str(constraint_id))
        self.canvas_view._edit_constraint_distance(cid)
        self.constraints_panel.refresh()

    def _on_constraint_delete_requested(self, constraint_id: object) -> None:
        """Handle a row's delete in the constraints panel (one undo step).

        Args:
            constraint_id: UUID of the constraint to delete
        """
        self._on_constraints_delete_requested([constraint_id])

    def _on_constraints_delete_requested(self, constraint_ids: list[object]) -> None:
        """Remove constraints from the panel as ONE undo step (#819).

        The body is the agent's ``remove_constraints`` operation; the panel's
        "delete all" sends every id in one request.
        """
        from open_garden_planner.core.operations import OperationRefused
        from open_garden_planner.ui.operations.constraints import remove_constraints

        graph = self.canvas_scene.constraint_graph
        ids = [str(cid) for cid in constraint_ids if self._as_uuid(cid) in graph.constraints]
        if not ids:
            return
        try:
            remove_constraints(self._agent_host.op_context, constraint_ids=ids)
        except OperationRefused as refused:
            # Never raised out of a Qt slot: an escaping exception aborts the app.
            logger.warning("Constraint removal refused: %s", refused)

    @staticmethod
    def _as_uuid(value: object) -> object:

        try:
            return value if isinstance(value, UUID) else UUID(str(value))
        except ValueError:
            return None

    def _init_object_snap_from_settings(self) -> None:
        """Initialize object snap state from persisted settings."""
        from open_garden_planner.app.settings import get_settings

        settings = get_settings()
        enabled = settings.object_snap_enabled
        self._object_snap_action.setChecked(enabled)
        self.canvas_view.set_object_snap_enabled(enabled)

        mid = settings.midpoint_snap_enabled
        self._midpoint_snap_action.setChecked(mid)
        self.canvas_view.set_midpoint_snap_enabled(mid)

        inter = settings.intersection_snap_enabled
        self._intersection_snap_action.setChecked(inter)
        self.canvas_view.set_intersection_snap_enabled(inter)

        near = settings.nearest_snap_enabled
        self._nearest_snap_action.setChecked(near)
        self.canvas_view.set_nearest_snap_enabled(near)

        perp = settings.perpendicular_snap_enabled
        self._perpendicular_snap_action.setChecked(perp)
        self.canvas_view.set_perpendicular_snap_enabled(perp)

        tan = settings.tangent_snap_enabled
        self._tangent_snap_action.setChecked(tan)
        self.canvas_view.set_tangent_snap_enabled(tan)

        dyn = settings.dynamic_input_enabled
        self._dynamic_input_action.setChecked(dyn)
        self.canvas_view.set_dynamic_input_enabled(dyn)

    def _on_toggle_preview_mode(self, checked: bool) -> None:
        """Handle toggle preview mode action."""
        self._run_set_view_state(fullscreen_preview=bool(checked), hide_recording=True)

    def _enter_preview_mode(self) -> None:
        """Enter fullscreen preview mode, hiding all UI chrome."""
        if self._preview_mode:
            return

        # Save current state so we can restore it
        self._pre_preview_state = {
            "grid_visible": self.canvas_view.grid_visible,
            "scale_bar_visible": self.canvas_view.scale_bar_visible,
            "labels_visible": self.canvas_scene.labels_enabled,
            "constraints_visible": self.canvas_scene.constraints_visible,
            "was_maximized": self.isMaximized(),
        }

        self._preview_mode = True

        # Deselect all objects (hides selection handles and annotations)
        self.canvas_scene.clearSelection()

        # Switch to select tool to cancel any in-progress drawing
        self.canvas_view.set_active_tool(ToolType.SELECT)

        # Hide UI chrome
        self.menuBar().hide()
        self.statusBar().hide()
        self.main_toolbar.hide()
        self.sidebar.hide()
        self._pre_preview_state["soil_overlay_toolbar_visible"] = (
            self.soil_overlay_toolbar.isVisible()
        )
        self.soil_overlay_toolbar.hide()
        self._workspace.set_chrome_visible(False)

        # Hide canvas overlays
        self.canvas_view.set_grid_visible(False)
        self.canvas_view.set_scale_bar_visible(False)
        self.canvas_scene.set_labels_visible(False)
        self.canvas_view.set_constraints_visible(False)

        # Go fullscreen
        self.showFullScreen()

        # Fit the canvas nicely after entering fullscreen. A member timer is
        # stopped on exit and on close: a pending singleShot outlived the
        # gesture and fired into the next test's teardown (PF-TST-14/41).
        timer = getattr(self, "_preview_fit_timer", None)
        if timer is None:
            timer = QTimer(self)
            timer.setSingleShot(True)
            timer.timeout.connect(self.canvas_view.fit_in_view)
            self._preview_fit_timer = timer
        timer.start(50)

    def _exit_preview_mode(self) -> None:
        """Exit fullscreen preview mode, restoring all UI chrome."""
        if not self._preview_mode:
            return

        self._preview_mode = False
        self._preview_action.setChecked(False)
        timer = getattr(self, "_preview_fit_timer", None)
        if timer is not None:
            timer.stop()

        # Restore UI chrome
        self.menuBar().show()
        self.statusBar().show()
        self.main_toolbar.show()
        self.sidebar.show()
        if (self._pre_preview_state or {}).get("soil_overlay_toolbar_visible"):
            self.soil_overlay_toolbar.show()
        self._workspace.set_chrome_visible(True)

        # Restore canvas overlays from saved state
        state = self._pre_preview_state or {}
        self.canvas_view.set_grid_visible(state.get("grid_visible", False))
        self.grid_action.setChecked(state.get("grid_visible", False))
        self.canvas_view.set_scale_bar_visible(state.get("scale_bar_visible", True))
        self._scale_bar_action.setChecked(state.get("scale_bar_visible", True))
        self.canvas_scene.set_labels_visible(state.get("labels_visible", True))
        self._labels_action.setChecked(state.get("labels_visible", True))
        self.canvas_view.set_constraints_visible(state.get("constraints_visible", True))
        self._constraints_action.setChecked(state.get("constraints_visible", True))

        # Restore window state
        if state.get("was_maximized", True):
            self.showMaximized()
        else:
            self.showNormal()

        self._pre_preview_state = None

    def keyPressEvent(self, event) -> None:
        """Handle preview-mode keys and an Esc nothing else consumed."""
        # One declaration for both Esc branches below (gate G7 counts a key per handler).
        is_escape = event.key() == declare_key(
            "GardenPlannerApp.keyPressEvent", Qt.Key.Key_Escape,
            view_only=(
                "Leaves the full-screen preview, or leaves the canvas's innermost mode or ends "
                "the active tool as picking another tool does (the agent's set_active_tool runs "
                "the same deactivate); a pending text note is settled by that tool's cancel()."
            ),
        )
        if event.key() == declare_key(
            "GardenPlannerApp.keyPressEvent", Qt.Key.Key_F11, op="set_view_state"
        ):
            self._run_set_view_state(fullscreen_preview=not self._preview_mode,
                                     hide_recording=True)
            event.accept()
            return
        if self._preview_mode and is_escape:
            # One Esc means the same thing wherever the focus is: first leave
            # the tool picked inside the preview, then leave the preview. When
            # the canvas has the focus it already consumed that first Esc; this
            # branch is what a focus in a panel or the search field reaches
            # (#829, FR-TOOL-ESC-01).
            if not self.canvas_view.handle_escape():
                self._exit_preview_mode()
            event.accept()
            return
        # An Esc that no focused widget consumed means what it means on the
        # canvas: right after a tool was picked, or while a drilled-down member
        # is edited, the focus is in a panel or the search field (manual test,
        # PR #783).
        if is_escape and self.canvas_view.handle_escape():
            event.accept()
            return
        super().keyPressEvent(event)

    def _on_toggle_grid(self, checked: bool) -> None:
        """Handle toggle grid action."""
        self._run_set_view_state(grid=bool(checked))

    def _on_toggle_snap(self, checked: bool) -> None:
        """Handle toggle snap action."""
        self._run_set_view_state(snap_to_grid=bool(checked))

    def _on_toggle_object_snap(self, checked: bool) -> None:
        """Handle toggle object snap action."""
        self._run_set_app_setting("object_snap_enabled", bool(checked))

    def _on_toggle_midpoint_snap(self, checked: bool) -> None:
        """Handle toggle midpoint snap action (Package A US-A3)."""
        self._run_set_app_setting("midpoint_snap_enabled", bool(checked))

    def _on_toggle_intersection_snap(self, checked: bool) -> None:
        """Handle toggle intersection snap action (Package A US-A3)."""
        self._run_set_app_setting("intersection_snap_enabled", bool(checked))

    def _on_toggle_nearest_snap(self, checked: bool) -> None:
        """Handle toggle nearest-point fallback snap (Package B US-B4)."""
        self._run_set_app_setting("nearest_snap_enabled", bool(checked))

    def _on_toggle_perpendicular_snap(self, checked: bool) -> None:
        """Handle toggle perpendicular snap (Package B US-B5)."""
        self._run_set_app_setting("perpendicular_snap_enabled", bool(checked))

    def _on_toggle_tangent_snap(self, checked: bool) -> None:
        """Handle toggle tangent snap (Package B US-B6)."""
        self._run_set_app_setting("tangent_snap_enabled", bool(checked))

    def _on_toggle_dynamic_input(self, checked: bool) -> None:
        """Handle toggle dynamic input action (Package A US-A4)."""
        self._run_set_app_setting("dynamic_input_enabled", bool(checked))

    def _on_align_left(self) -> None:
        """Align selected objects to the left edge."""
        from open_garden_planner.core.alignment import AlignMode
        self.canvas_view.align_selected(AlignMode.LEFT)

    def _on_align_right(self) -> None:
        """Align selected objects to the right edge."""
        from open_garden_planner.core.alignment import AlignMode
        self.canvas_view.align_selected(AlignMode.RIGHT)

    def _on_align_top(self) -> None:
        """Align selected objects to the top edge."""
        from open_garden_planner.core.alignment import AlignMode
        self.canvas_view.align_selected(AlignMode.TOP)

    def _on_align_bottom(self) -> None:
        """Align selected objects to the bottom edge."""
        from open_garden_planner.core.alignment import AlignMode
        self.canvas_view.align_selected(AlignMode.BOTTOM)

    def _on_align_center_h(self) -> None:
        """Align selected objects to horizontal center."""
        from open_garden_planner.core.alignment import AlignMode
        self.canvas_view.align_selected(AlignMode.CENTER_H)

    def _on_align_center_v(self) -> None:
        """Align selected objects to vertical center."""
        from open_garden_planner.core.alignment import AlignMode
        self.canvas_view.align_selected(AlignMode.CENTER_V)

    def _on_distribute_horizontal(self) -> None:
        """Distribute selected objects with equal horizontal spacing."""
        from open_garden_planner.core.alignment import DistributeMode
        self.canvas_view.distribute_selected(DistributeMode.HORIZONTAL)

    def _on_distribute_vertical(self) -> None:
        """Distribute selected objects with equal vertical spacing."""
        from open_garden_planner.core.alignment import DistributeMode
        self.canvas_view.distribute_selected(DistributeMode.VERTICAL)

    def _on_arrange_front(self) -> None:
        """Bring the selected objects to the front of their layer."""
        from open_garden_planner.core.stacking import ArrangeMode
        self.canvas_view.arrange_selected(ArrangeMode.BRING_TO_FRONT)

    def _on_arrange_forward(self) -> None:
        """Bring the selected objects one step forward."""
        from open_garden_planner.core.stacking import ArrangeMode
        self.canvas_view.arrange_selected(ArrangeMode.BRING_FORWARD)

    def _on_arrange_backward(self) -> None:
        """Send the selected objects one step backward."""
        from open_garden_planner.core.stacking import ArrangeMode
        self.canvas_view.arrange_selected(ArrangeMode.SEND_BACKWARD)

    def _on_arrange_back(self) -> None:
        """Send the selected objects to the back of their layer."""
        from open_garden_planner.core.stacking import ArrangeMode
        self.canvas_view.arrange_selected(ArrangeMode.SEND_TO_BACK)

    def _on_zoom_in(self) -> None:
        """Handle zoom in action."""
        self._zoom_by(1.1)

    def _on_zoom_out(self) -> None:
        """Handle zoom out action."""
        self._zoom_by(1 / 1.1)

    def _zoom_by(self, factor: float) -> None:
        """Zoom the plan by ``factor`` through ``set_view_state``: the limits and the anchor
        (the point under the cursor, when it is on the canvas) as ``zoom_in`` keeps them."""
        view = self.canvas_view
        target = max(view.min_zoom, min(view.max_zoom, view.zoom_factor * factor))
        self._run_set_view_state(zoom=target, zoom_at_cursor=True)

    def _on_fit_to_window(self) -> None:
        """Handle fit to window action."""
        self._run_set_view_state(fit="plan")

    def _update_theme_menu_state(self) -> None:
        """Update theme menu state from settings."""
        from open_garden_planner.app.settings import get_settings

        settings = get_settings()
        current_theme = settings.theme_mode

        # Update checkboxes
        self._light_theme_action.setChecked(current_theme == ThemeMode.LIGHT)
        self._dark_theme_action.setChecked(current_theme == ThemeMode.DARK)
        self._system_theme_action.setChecked(current_theme == ThemeMode.SYSTEM)

    def _on_theme_changed(self, mode: ThemeMode) -> None:
        """Handle theme change action.

        Args:
            mode: New theme mode to apply
        """
        # The operation stores the mode, applies the theme and ticks the three entries. The
        # entry that is already ticked still re-applies the theme (System re-reads the
        # operating system's scheme), as it always did.
        if not self._run_set_app_setting("theme_mode", mode.value):
            self._view_controls.apply_setting("theme_mode")

        # Show feedback
        # The menu entry's own (translated) name, without its mnemonic marker —
        # never the enum's value, which is English in every language (#792).
        theme_name = {
            ThemeMode.LIGHT: self._light_theme_action,
            ThemeMode.DARK: self._dark_theme_action,
            ThemeMode.SYSTEM: self._system_theme_action,
        }[mode].text().replace("&", "")
        self.statusBar().showMessage(self.tr("Theme changed to {theme}").format(theme=theme_name), 2000)

    def _update_language_menu_state(self) -> None:
        """Update language menu checkmarks from settings."""
        from open_garden_planner.app.settings import get_settings

        current_lang = get_settings().language
        for lang_code, action in self._language_actions.items():
            action.setChecked(lang_code == current_lang)

    def _on_language_changed(self, lang_code: str) -> None:
        """Handle language change action.

        Args:
            lang_code: New language code (e.g. 'en', 'de')
        """
        # No change needed, or refused: the entry is ticked as the setting says.
        if not self._run_set_app_setting("language", lang_code):
            return

        # Show restart-required message
        from open_garden_planner.core.i18n import SUPPORTED_LANGUAGES

        lang_name = SUPPORTED_LANGUAGES.get(lang_code, lang_code)
        QMessageBox.information(
            self,
            self.tr("Language Changed"),
            self.tr(
                "Language has been set to {language}.\n\n"
                "Please restart the application for the change to take effect."
            ).format(language=lang_name),
        )

    def _on_reference_point_tool(self) -> None:
        """Arm the Reference point tool from the Garden menu (#666)."""
        self.canvas_view.set_active_tool(ToolType.REFERENCE_POINT)

    def _on_tool_selected(self, tool_type: ToolType) -> None:
        """Handle tool selection from toolbar.

        Args:
            tool_type: The selected tool type
        """
        self.canvas_view.set_active_tool(tool_type)

    def _on_gallery_item_selected(self, item: object) -> None:
        """Handle gallery item selection - update toolbar and pass plant info.

        Args:
            item: The GalleryItem that was selected
        """
        # Toolbar highlight sync is driven by `canvas_view.tool_type_changed`
        # (see `_sync_toolbar_state_by_type`, #304); the gallery's own
        # `tool_selected` has already activated the tool by the time this
        # slot runs, so no direct toolbar call is needed here.

        # Pass plant category/species to the active circle tool
        from open_garden_planner.core.tools.circle_tool import CircleTool

        active_tool = self.canvas_view.active_tool
        if isinstance(active_tool, CircleTool):
            category = getattr(item, "plant_category", None)
            species = getattr(item, "species", "")
            active_tool.set_plant_info(category=category, species=species)

    def _sync_toolbar_state_by_type(self, tool_type: ToolType) -> None:
        """Sync toolbar button states when the active tool changes.

        Keyed off the ``ToolType`` enum rather than the (possibly translated)
        display name — see #304. Every tool button lives on exactly one of
        the two exclusive-group toolbars, so both are told about every tool
        change: whichever toolbar owns ``tool_type`` highlights its button,
        the other toolbar unchecks whatever it had checked.

        Args:
            tool_type: The ToolType that just became active.
        """
        self.main_toolbar.set_active_tool(tool_type)
        self.constraint_toolbar.set_active_tool(tool_type)

    def _on_active_layer_changed(self, layer_id) -> None:
        """Handle active layer change from layers panel.

        Args:
            layer_id: UUID of the newly active layer
        """
        try:
            layer = self.canvas_scene.get_layer_by_id(layer_id)
            if layer:
                self.canvas_scene.set_active_layer(layer)
        except RuntimeError:
            # Scene has been deleted, ignore
            pass

    def _on_food_forest_requested(self) -> None:
        from open_garden_planner.ui.operations.plan_setup import create_food_forest_layers

        # Nothing to add is a silent no-op, as the panel button always was (#833).
        self._run_plan_setup(create_food_forest_layers)

    def _on_auto_assignment_requested(self, enabled: bool) -> None:
        from open_garden_planner.ui.operations.plan_setup import set_permaculture_auto_assign

        self._run_plan_setup(set_permaculture_auto_assign, enabled=enabled)

    @staticmethod
    def layer_refusal_messages() -> dict[str, str]:
        """The status text the Layers panel's writes show for each refusal code
        (``layers.LAYER_PANEL_CODES``; ``unchanged`` is never shown)."""
        from PyQt6.QtCore import QCoreApplication

        from open_garden_planner.core.tools.refusal_messages import common_messages

        gone = QCoreApplication.translate("GardenPlannerApp", "The layer is no longer in the plan")
        return {
            **common_messages(),
            "invalid_layer_id": gone,
            "unknown_layer": gone,
            "empty_name": QCoreApplication.translate(
                "GardenPlannerApp", "A layer name must contain at least one character"),
            "unchanged": QCoreApplication.translate(
                "GardenPlannerApp", "The layer already looks like that"),
            "locked_layer": QCoreApplication.translate(
                "GardenPlannerApp", "The layer is locked; unlock it before deleting it"),
            "last_layer": QCoreApplication.translate(
                "GardenPlannerApp", "A plan always keeps at least one layer"),
        }

    def _run_layer_operation(self, operation: Any, **params: Any) -> bool:
        """Run a Layers-panel write through its operation, as the agent's tool does
        (#826 group B); ``True`` when it ran.

        A request that changes nothing is silent, as the panel always was; any other
        refusal shows its translated text in the status bar. Never raises out of a slot.
        """
        from open_garden_planner.core.operations import OperationRefused
        from open_garden_planner.core.tools.refusal_messages import message_for

        try:
            operation(self._agent_host.op_context, **params)
        except OperationRefused as refused:
            if refused.code != "unchanged":
                self._show_status_message(
                    message_for(self.layer_refusal_messages(), refused), 5000)
            return False
        except RuntimeError:
            # Scene has been deleted, ignore
            return False
        return True

    def _on_layer_add_requested(self, name: str) -> None:
        """Create a new layer at the top of the order (undoable): ``create_layer``.

        Args:
            name: Unique name computed by the layers panel
        """
        from open_garden_planner.ui.operations.layers import create_layer

        self._run_layer_operation(create_layer, name=name)

    def _on_layers_reordered(self, new_order) -> None:
        """Handle layer reordering from layers panel (undoable).

        Args:
            new_order: New list of layers in order
        """
        from open_garden_planner.core.operations import OperationRefused
        from open_garden_planner.ui.operations.layers import reorder_layers

        try:
            # The panel lists the top layer first; the operation takes the order
            # bottom to top (the agent's reorder_layers runs the same body, #813).
            reorder_layers(
                self._agent_host.op_context,
                layer_ids=[str(lyr.id) for lyr in reversed(new_order)],
            )
        except OperationRefused as refused:
            # A no-op drag pushes no step, silently. Any other refusal cannot come
            # from the panel's own rows; it is logged, never raised: an exception
            # escaping a Qt slot aborts the app.
            if refused.code != "unchanged":
                logger.warning("Layer reorder refused: %s", refused)
        except RuntimeError:
            # Scene has been deleted, ignore
            pass

    def _on_layer_renamed(self, layer_id, new_name: str) -> None:
        """Handle layer rename from layers panel (undoable): ``rename_layer``.

        An unchanged name does nothing, silently.

        Args:
            layer_id: UUID of the layer to rename
            new_name: Requested new name
        """
        from open_garden_planner.ui.operations.layers import rename_layer

        self._run_layer_operation(rename_layer, layer_id=str(layer_id), name=new_name)

    def _on_layer_deleted(self, layer_id) -> None:
        """Handle layer deletion from layers panel (undoable): ``delete_layer``.

        A locked layer is refused, as it is for the agent (#826 group B, the
        coordinator's policy): deleting a layer moves its objects, which the lock
        protects. The user unlocks it first.

        Args:
            layer_id: UUID of the layer to delete
        """
        from open_garden_planner.ui.operations.layers import delete_layer

        try:
            layer = self.canvas_scene.get_layer_by_id(layer_id)
            if layer is None or len(self.canvas_scene.layers) <= 1:
                return  # Must keep at least one layer (the panel's silent rule)
            replacement = self.canvas_scene.get_layer_replacement(layer_id)
        except RuntimeError:
            return  # Scene has been deleted, ignore
        if not layer.locked and replacement is not None and replacement.locked:
            # The GUI's own check (the operation does not make it): the objects
            # would land on a locked layer.
            self.statusBar().showMessage(
                self.tr(
                    "Cannot delete the layer because its replacement layer is locked."
                ),
                5000,
            )
            return
        self._run_layer_operation(delete_layer, layer_id=str(layer_id))

    def _on_layer_visibility_change_requested(self, layer_id, visible: bool) -> None:
        """Toggle a layer's visibility (undoable): ``set_layer_property``.

        Args:
            layer_id: UUID of the layer
            visible: New visibility state
        """
        from open_garden_planner.ui.operations.layers import set_layer_property

        self._run_layer_operation(set_layer_property, layer_id=str(layer_id), visible=visible)

    def _on_layer_lock_change_requested(self, layer_id, locked: bool) -> None:
        """Toggle a layer's lock state (undoable): ``set_layer_property``.

        Args:
            layer_id: UUID of the layer
            locked: New lock state
        """
        from open_garden_planner.ui.operations.layers import set_layer_property

        self._run_layer_operation(set_layer_property, layer_id=str(layer_id), locked=locked)

    def _on_layer_opacity_committed(self, layer_id, old: float, new: float) -> None:
        """Commit an opacity change as one undoable step: ``set_layer_property``.

        The slider has already previewed ``new`` on the layer; the operation takes the
        value snapshotted at the drag's start as ``previous_opacity`` (GUI-only), which
        one undo restores.

        Args:
            layer_id: UUID of the layer
            old: Opacity before the change (snapshotted at drag start)
            new: Final opacity
        """
        from open_garden_planner.ui.operations.layers import set_layer_property

        self._run_layer_operation(
            set_layer_property, layer_id=str(layer_id), opacity=new, previous_opacity=old)

    def _on_scene_active_layer_changed(self, layer) -> None:
        """Sync the layers panel selection with the scene's active layer.

        Args:
            layer: The newly active Layer (or None)
        """
        try:
            if layer is not None:
                self.layers_panel.select_layer(layer.id)
        except RuntimeError:
            # Panel has been deleted, ignore
            pass

    def _on_layer_auto_unhidden(self, layer_id) -> None:
        """Update the layers panel when the scene auto-unhides a hidden layer."""
        self.layers_panel.refresh_layer_visibility(layer_id, True)
        self._project_manager.mark_dirty()

    def _on_scene_changed_for_plant_search(self) -> None:
        """Coalesce bursts of scene changes into a single debounced refresh."""
        with contextlib.suppress(RuntimeError):
            self._plant_search_refresh_timer.start()

    def _refresh_plant_search_panel(self) -> None:
        """Refresh the plant search panel (debounce timer slot)."""
        with contextlib.suppress(RuntimeError):
            self.plant_search_panel.refresh_plant_list()

    def _effective_selection(self) -> list[Any]:
        """The selection the panels act on, with a fallback for test doubles.

        Production views expose ``effective_selection`` (group drill-down). A
        narrow test fixture can replace ``canvas_view`` with an older stub; it
        still has the scene, so fall back to ``selectedItems`` instead of
        raising from a deferred signal during teardown.
        """
        effective = getattr(self.canvas_view, "effective_selection", None)
        if callable(effective):
            return list(effective())
        try:
            return list(self.canvas_scene.selectedItems())
        except RuntimeError:
            return []

    def _on_selection_changed(self) -> None:
        """Handle selection changes in the canvas scene."""
        # A genuine selection change clears per-panel dismissals so a newly
        # selected item re-opens its contextual panels even if the user had
        # closed them for the previous selection (US-226). This runs before the
        # _update_*_panel slots (connected after this one) call set_selection_pinned.
        self._sidebar_controller.reset_selection_dismissals()
        # Guard against accessing deleted scene (can happen during shutdown or dialog execution)
        try:
            selected_items = self._effective_selection()
            count = len(selected_items)
            self.update_selection(count, selected_items)
        except RuntimeError:
            # Scene has been deleted, ignore
            pass

    def refresh_custom_plants(self) -> None:
        """Reload every open Manage Custom Plants dialog after an agent's library write (#822)."""
        from open_garden_planner.ui.dialogs.custom_plants_dialog import CustomPlantsDialog

        CustomPlantsDialog.refresh_open()

    def _on_manage_custom_plants(self) -> None:
        """Handle Manage Custom Plants action."""
        from open_garden_planner.ui.dialogs import CustomPlantsDialog

        dialog = CustomPlantsDialog(self)
        dialog.exec()

    def _on_check_companion_planting(self) -> None:
        """Run whole-plan companion planting analysis and show report."""
        from open_garden_planner.ui.dialogs.companion_check_dialog import (
            CompanionCheckDialog,
            analyse_plan,
        )

        lang = self._current_lang()
        beneficial, antagonistic = analyse_plan(
            scene=self.canvas_scene,
            service=self._companion_service,
            radius_cm=self._companion_radius_cm,
            species_name_fn=self._companion_species_name,
            is_plant_fn=self._is_canvas_plant,
            lang=lang,
        )

        dialog = CompanionCheckDialog(
            beneficial=beneficial,
            antagonistic=antagonistic,
            service=self._companion_service,
            scene=self.canvas_scene,
            lang=lang,
            parent=self,
        )
        dialog.exec()

    @staticmethod
    def _current_lang() -> str:
        """Return the current app language code (shared resolver)."""
        from open_garden_planner.app.settings import active_language
        return active_language()

    def _resolved_google_maps_api_key(self) -> str:
        """Resolve the Google Maps key without copying environment secrets."""
        from open_garden_planner.services.google_maps_service import resolve_api_key

        # The one resolution the agent's load_satellite_background uses too (#834).
        return resolve_api_key()

    def _update_satellite_menu_state(self) -> None:
        """Refresh satellite action availability after settings changes."""
        action = getattr(self, "_load_satellite_action", None)
        if action is None:
            return

        enabled = bool(self._resolved_google_maps_api_key())
        action.setEnabled(enabled)
        if enabled:
            hint = self.tr(
                "Pick an area on Google Maps and load it as a true-to-scale "
                "satellite background"
            )
        else:
            hint = self.tr(
                "Set a Google Maps API key in Preferences or "
                "OGP_GOOGLE_MAPS_KEY in your .env file to enable satellite "
                "background loading"
            )
        action.setStatusTip(hint)
        action.setToolTip(hint)

    def _on_preferences(self, *, assistant: bool = False) -> None:
        """Handle Preferences action; apply Agent API changes live."""
        from open_garden_planner.app.settings import get_settings
        from open_garden_planner.ui.dialogs import PreferencesDialog

        settings = get_settings()

        def _agent_api_state() -> tuple[bool, int, bool, str]:
            # Include writes-enabled + token so toggling AI editing or
            # regenerating the token also restarts the server (re-registering the
            # write tools / applying the new token).
            return (
                settings.agent_api_enabled,
                settings.agent_api_port,
                settings.agent_api_writes_enabled,
                settings.agent_api_token if settings.agent_api_writes_enabled else "",
            )

        before = _agent_api_state()
        dialog = PreferencesDialog(self, operation_context=self._agent_host.op_context)
        if assistant:
            dialog.show_assistant()
        try:
            accepted = dialog.exec()
        finally:
            # #986 review: the dialog is not WA_DeleteOnClose, and its unit spin
            # boxes stay connected to profile_changed; do not leave a hidden
            # responder behind after every Preferences visit.
            dialog.deleteLater()
        if accepted:
            if self.assistant_dock.isVisible() or self._assistant_host.state == "running":
                self.assistant_dock.refresh()
            self._apply_unit_setting()
            self._update_satellite_menu_state()
            self._workspace.apply_look_settings()  # 3D quality, reduced motion (L1.4), sky (L7)
            # Canvas (#321): touch gestures take effect at once, like the look settings.
            self.canvas_view.set_touch_gestures_enabled(settings.touch_gestures_enabled)
            after = _agent_api_state()
            if before != after:
                # Restart so a toggle, port, writes or token change takes effect.
                self._stop_agent_api()
                if after[0]:
                    self._start_agent_api()

    def _on_insert_guild(self) -> None:
        from open_garden_planner.ui.dialogs.insert_guild_dialog import InsertGuildDialog

        dialog = InsertGuildDialog(self.canvas_scene, auto_assign=self._project_manager.auto_assign_permaculture_layers,
                                    parent=self)
        if dialog.exec() and dialog.request is not None:
            from open_garden_planner.core.operations import OperationRefused
            from open_garden_planner.ui.operations.guilds import insert_guild

            try:
                insert_guild(self._agent_host.op_context, **dialog.request)
            except OperationRefused as refused:
                # The dialog checked the same answers a moment ago: a refusal means the
                # plan changed under it (an agent's edit). Said, never raised in a slot.
                logger.warning("Guild not inserted: %s", refused)
                self._show_status_message(
                    self.tr("The guild was not inserted; the plan changed meanwhile"), 5000
                )
                return
            self._update_companion_panel()

    def _on_search_plant_database(self) -> None:
        """Handle Search Plant Database action."""
        from open_garden_planner.core.plant_regions import region_of
        from open_garden_planner.services import PlantAPIManager
        from open_garden_planner.ui.dialogs import PlantSearchDialog

        # Preferences credentials with environment fallback (one factory).
        api_manager = PlantAPIManager.from_settings()

        dialog = PlantSearchDialog(
            api_manager,
            self,
            plan_region=region_of(self._project_manager.location),
        )
        if dialog.exec():
            # User selected a plant species
            plant_data = dialog.selected_plant
            if plant_data:
                # Check if there's a selected plant item to update
                selected_items = self._effective_selection()
                from open_garden_planner.core.object_types import ObjectType

                # Find a plant item in selection
                plant_item = None
                for item in selected_items:
                    if hasattr(item, 'object_type') and item.object_type in (
                        ObjectType.TREE,
                        ObjectType.SHRUB,
                        ObjectType.PERENNIAL,
                    ):
                        plant_item = item
                        break

                if plant_item:
                    self._apply_searched_species(plant_item, plant_data)
                else:
                    # No plant selected - show message
                    self.statusBar().showMessage(
                        self.tr("Select a plant object (tree, shrub, or perennial) to assign species data"),
                        5000,
                    )

    @staticmethod
    def species_refusal_messages() -> dict[str, str]:
        """The status text Search Plant Database shows for each refusal of its apply
        (``network.APPLY_SPECIES_CODES`` and ``libraries.APPLY_CUSTOM_SPECIES_CODES``)."""
        from PyQt6.QtCore import QCoreApplication

        from open_garden_planner.core.tools.refusal_messages import common_messages

        return {
            **common_messages(),
            "not_a_plant": QCoreApplication.translate(
                "GardenPlannerApp",
                "Select a plant object (tree, shrub, or perennial) to assign species data"
            ),
            "unchanged": QCoreApplication.translate("GardenPlannerApp", "The plant already has this species data"),
            "invalid_species": QCoreApplication.translate("GardenPlannerApp", "The species record is incomplete"),
            "not_a_bool": QCoreApplication.translate("GardenPlannerApp", "The species record is incomplete"),
            "unknown_plant": QCoreApplication.translate(
                "GardenPlannerApp", "The custom plant no longer exists"
            ),
        }

    def _apply_searched_species(self, plant_item: Any, plant_data: Any) -> None:
        """Give the selected plant the species the search dialog returned (#834).

        Through ``apply_custom_species`` when the chosen result is a custom-library plant,
        or ``apply_species_record`` for a bundled/online record: one undo step that sets
        the species data (merged with the bundled calendar), the plant's species name and
        its footprint. The question about a conflicting manual spacing override is asked
        here for a bundled/online record only, and its answer is that operation's
        ``apply_database_size``; a custom record uses the panel's field-edit rule.
        """
        from open_garden_planner.core.tools.refusal_messages import message_for
        from open_garden_planner.services.bundled_species_db import merge_calendar_data
        from open_garden_planner.ui.operations.libraries import apply_custom_species
        from open_garden_planner.ui.operations.network import (
            apply_species_record,
            require_species_target,
        )
        from open_garden_planner.ui.plant_species_assignment import (
            confirm_apply_database_values,
            species_override_conflicts,
        )

        context = self._agent_host.op_context
        item_id = str(plant_item.item_id)
        record = plant_data.to_dict()
        custom_plant_id = (
            str(record.get("source_id") or "")
            if record.get("data_source") == "custom"
            else ""
        )
        try:
            # A locked, grouped or constrained plant is refused BEFORE the question
            # below: asking first and refusing after would waste the user's answer.
            require_species_target(context, item_id)
            if custom_plant_id:
                # A custom record uses the panel's field-edit rule; it has no
                # "apply the database values?" question (#1168).
                apply_custom_species(
                    context,
                    item_id=item_id,
                    plant_id=custom_plant_id,
                )
            else:
                apply_database_size = True
                if species_override_conflicts(
                    plant_item, merge_calendar_data(dict(record))
                ):
                    apply_database_size = confirm_apply_database_values(self)
                apply_species_record(
                    context,
                    item_id=item_id,
                    species=record,
                    apply_database_size=apply_database_size,
                )
        except OperationRefused as refused:
            status = self.statusBar()
            if status is not None:
                status.showMessage(message_for(self.species_refusal_messages(), refused), 5000)
            return
        self._update_plant_database_panel()
        self.statusBar().showMessage(
            self.tr("Updated plant with species: {name}").format(name=plant_data.common_name),
            3000,
        )

    def _on_keyboard_shortcuts(self) -> None:
        """Handle Keyboard Shortcuts action."""
        from open_garden_planner.ui.dialogs import ShortcutsDialog

        dialog = ShortcutsDialog(self)
        dialog.exec()

    def agent_api_running_url(self) -> str | None:
        """The Agent API's connect URL if the server is actually running, else
        None — the one place both the Help menu and Preferences dialog (D1.6)
        ask "is there a live server to register?" so neither can reconstruct
        a URL from settings/widget state and hand a dead endpoint to an AI
        client's config.
        """
        if self._agent_server is not None and self._agent_server.is_running:
            return self._agent_server.url
        return None

    def agent_api_write_token(self) -> str | None:
        """The bearer token to hand a client, or None if writes aren't live.

        Returns the token the *running server* was started with — never the raw
        settings value — so the Connect dialog can only ever hand out a token the
        live server will actually accept. Regenerating the token in Preferences
        without saving persists a new settings value but doesn't restart the
        server; deriving from the server (like ``agent_api_running_url``) avoids
        registering a client with a token the server would reject.
        """
        server = self._agent_server
        if server is None or not server.is_running:
            return None
        return server.write_token

    def _on_connect_ai_assistant(self) -> None:
        """Handle Connect AI Assistant action (US-D1.6)."""
        from open_garden_planner.app.settings import get_settings
        from open_garden_planner.ui.dialogs import ConnectAiAssistantDialog

        dialog = ConnectAiAssistantDialog(
            self.agent_api_running_url(),
            self,
            token=self.agent_api_write_token(),
            enabled_in_settings=get_settings().agent_api_enabled,
        )
        dialog.exec()

    def _on_about(self) -> None:
        """Handle About action."""
        from pathlib import Path

        from PyQt6.QtCore import Qt
        from PyQt6.QtGui import QPixmap
        from PyQt6.QtWidgets import QDialog, QHBoxLayout, QVBoxLayout

        # Create custom about dialog to show logo
        dialog = QDialog(self)
        dialog.setWindowTitle(self.tr("About Open Garden Planner"))
        dialog.setFixedSize(450, 320)

        layout = QVBoxLayout(dialog)

        # Top row: logo + text
        top_layout = QHBoxLayout()

        # Logo on the left
        icon_path = Path(__file__).parent.parent / "resources" / "icons" / "OGP_logo.png"
        if icon_path.exists():
            logo_label = QLabel()
            pixmap = QPixmap(str(icon_path))
            scaled_pixmap = pixmap.scaled(
                128, 128, Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation
            )
            logo_label.setPixmap(scaled_pixmap)
            logo_label.setAlignment(Qt.AlignmentFlag.AlignTop)
            top_layout.addWidget(logo_label)

        # Text on the right
        text_layout = QVBoxLayout()
        text_layout.setAlignment(Qt.AlignmentFlag.AlignTop)

        title_label = QLabel("<h2>Open Garden Planner</h2>")
        text_layout.addWidget(title_label)

        from open_garden_planner.services.update_checker import get_current_version

        version_label = QLabel(self.tr("<p>Version {v}</p>").format(v=get_current_version()))
        text_layout.addWidget(version_label)

        description_label = QLabel(
            self.tr("<p>Precision garden planning for passionate gardeners.</p>"
            "<p>Free and open source under GPLv3.</p>")
        )
        description_label.setWordWrap(True)
        text_layout.addWidget(description_label)

        link_label = QLabel(
            "<p><a href='https://github.com/cofade/open-garden-planner'>"
            "github.com/cofade/open-garden-planner</a></p>"
        )
        link_label.setOpenExternalLinks(True)
        text_layout.addWidget(link_label)

        text_layout.addStretch()
        top_layout.addLayout(text_layout)
        layout.addLayout(top_layout)

        # Data sources button
        from PyQt6.QtWidgets import QPushButton
        data_sources_btn = QPushButton(self.tr("Data Sources && Licenses"))
        bind_signal(
            data_sources_btn.clicked,
            lambda: self._on_data_sources_about(),
            view_only="Shows the data sources and licences.",
        )
        layout.addWidget(data_sources_btn)

        dialog.exec()

    def _on_data_sources_about(self) -> None:
        """Show data sources and licenses dialog."""
        from PyQt6.QtWidgets import QDialog, QTextEdit, QVBoxLayout

        dialog = QDialog(self)
        # A window title has no mnemonics, so the "&&" escape that gives the button
        # its single ampersand would be displayed literally here.
        dialog.setWindowTitle(self.tr("Data Sources && Licenses").replace("&&", "&"))
        dialog.setMinimumSize(500, 400)

        layout = QVBoxLayout(dialog)

        text_edit = QTextEdit()
        text_edit.setReadOnly(True)
        text_edit.setHtml(self._get_data_sources_html())
        layout.addWidget(text_edit)

        dialog.exec()

    def _get_data_sources_html(self) -> str:
        """Build the HTML content for the data sources & licenses dialog."""
        parts = [
            self.tr("<h3>Data Sources & Licenses</h3>"),
            self.tr("<p>Open Garden Planner uses data from the following sources:</p>"),
            self.tr("<h4>Online plant databases</h4>"),
            "<ul>",
            self.tr(
                "<li><b>Permapeople</b> — "
                "<a href='https://permapeople.org'>permapeople.org</a><br>"
                "License: CC BY-SA 4.0 (Creative Commons Attribution-ShareAlike 4.0)<br>"
                "Data is curated from public horticultural sources and available "
                "under a share-alike license.</li>"
            ),
            self.tr(
                "<li><b>Trefle</b> — "
                "<a href='https://trefle.io'>trefle.io</a><br>"
                "Attribution required per their API terms of service.</li>"
            ),
            self.tr(
                "<li><b>Perenual</b> — "
                "<a href='https://perenual.com'>perenual.com</a><br>"
                "Free for personal and commercial use.</li>"
            ),
            "</ul>",
            self.tr("<h4>Bundled data</h4>"),
            "<ul>",
            self.tr(
                "<li><b>Species database</b> — RHS, Cornell University, "
                "Royal Botanic Gardens Kew, USDA/GRIN-Global, "
                "University of Minnesota, Oregon State University "
                "(all species except the Arizona lower-desert set below)</li>"
            ),
            self.tr(
                "<li><b>Companion planting</b> — RHS Companion Planting guide, "
                "Louise Riotte 'Carrots Love Tomatoes', "
                "Rodale's 'Companion Planting for Vegetables'</li>"
            ),
            self.tr(
                "<li><b>Seed viability</b> — Oregon State University Extension, "
                "Johnny's Selected Seeds, Mother Earth News, RHS</li>"
            ),
            self.tr(
                "<li><b>Soil amendments</b> — Rodale, RHS, USDA Extension</li>"
            ),
            self.tr(
                "<li><b>USDA PLANTS symbols</b> — USDA, NRCS. The PLANTS Database, "
                "<a href='https://plants.usda.gov'>plants.usda.gov</a>. "
                "Public domain.</li>"
            ),
            self.tr(
                "<li><b>Arizona lower-desert species</b> — 41 records "
                "hand-compiled by a contributor. Soil pH, hardiness zone, "
                "mature size, water, pollination and days to maturity are cited "
                "per species "
                "(University of Arizona Extension, Arizona-Sonora Desert "
                "Museum, Arizona Municipal Water Users Association, USDA "
                "PLANTS, a few other extension pages) or marked uncertain; "
                "all other fields are not "
                "verified against a cited reference. Nitrogen-fixer "
                "functions cite their own sources (docs: PROVENANCE.md).</li>"
            ),
            "</ul>",
            self.tr("<h4>Icons</h4>"),
            "<ul>",
            self.tr("<li><b>Tabler Icons</b> — MIT License</li>"),
            self.tr("<li><b>UI icons</b> — GPLv3 (original work)</li>"),
            "</ul>",
            self.tr(
                "<p>All bundled data files are licensed under CC BY-SA 4.0. "
                "See <code>resources/data/PROVENANCE.md</code> for details.</p>"
            ),
        ]
        return "".join(parts)

    # Public methods for updating status bar

    def _apply_unit_setting(self) -> None:
        from open_garden_planner.config.settings import get_settings
        get_unit_preference().set_profile(get_settings().unit_profile)

    def _on_unit_system_changed(self, _profile: object) -> None:
        self.update_coordinates(*self._last_cursor_cm)
        selected = self.canvas_scene.selectedItems()
        self.update_selection(len(selected), selected)

    def update_coordinates(self, x: float, y: float) -> None:
        """Update the coordinate display in the status bar.

        Args:
            x: X coordinate in centimeters
            y: Y coordinate in centimeters
        """
        self._last_cursor_cm = (x, y)
        self._refresh_geo_readout()
        self.coord_label.setText(self.tr("X: {x}  Y: {y}").format(
            x=length_text(x, style=LengthStyle.COORDINATE),
            y=length_text(y, style=LengthStyle.COORDINATE)))

    def _refresh_geo_readout(self) -> None:
        """Show the cursor's latitude and longitude while the plan is georeferenced (#1041).

        Hidden without a georeference. A point the projection cannot invert (beyond a
        pole or half the world away) shows a dash rather than a wrong position.
        """
        label = getattr(self, "geo_label", None)
        project = getattr(self, "_project_manager", None)
        if label is None or project is None:
            return
        georef = project.georeference
        if georef is None:
            label.hide()
            return
        x, y = getattr(self, "_last_cursor_cm", (0.0, 0.0))
        try:
            lat, lon = scene_to_gps(x, y, georef, north_angle_deg=project.north_angle_deg)
            text = format_lat_lon(lat, lon)
        except GeoreferenceError:
            text = "—"
        shown = self.tr("GPS: {position}").format(position=text)
        if label.text() != shown:
            label.setText(shown)
        if label.isHidden():
            label.show()

    def update_zoom(self, zoom_percent: float) -> None:
        """Update the zoom display in the status bar.

        Args:
            zoom_percent: Zoom level as percentage (100 = 100%)
        """
        initial_fit = getattr(self, "_initial_fit_timer", None)
        if initial_fit is not None and initial_fit.isActive():
            initial_fit.stop()
        self.zoom_label.setText(f"{zoom_percent:.0f}%")

    def update_selection(self, count: int, selected_items: list | None = None) -> None:
        """Update the selection info in the status bar.

        Args:
            count: Number of selected objects
            selected_items: List of selected QGraphicsItems (optional)
        """
        if count == 0:
            self.selection_label.setText(self.tr("No selection"))
        elif count == 1:
            # For single selection, show area and perimeter if available
            if selected_items:
                item = selected_items[0]
                measurements = calculate_area_and_perimeter(item)
                if measurements:
                    area, perimeter = measurements
                    area_str = area_text(area)
                    length_str = length_text(perimeter)
                    self.selection_label.setText(
                        self.tr("1 object | Area: {area} | Perimeter: {perimeter}").format(
                            area=area_str, perimeter=length_str
                        )
                    )
                else:
                    self.selection_label.setText(self.tr("1 object selected"))
            else:
                self.selection_label.setText(self.tr("1 object selected"))
        else:
            # For multiple selection, show total area and perimeter
            if selected_items:
                total_area = 0.0
                total_perimeter = 0.0
                measurable_count = 0

                for item in selected_items:
                    measurements = calculate_area_and_perimeter(item)
                    if measurements:
                        area, perimeter = measurements
                        total_area += area
                        total_perimeter += perimeter
                        measurable_count += 1

                if measurable_count > 0:
                    area_str = area_text(total_area)
                    length_str = length_text(total_perimeter)
                    self.selection_label.setText(
                        self.tr(
                            "{count} objects | Total Area: {area} | Total Perimeter: {perimeter}"
                        ).format(count=count, area=area_str, perimeter=length_str)
                    )
                else:
                    self.selection_label.setText(self.tr("{count} objects selected").format(count=count))
            else:
                self.selection_label.setText(self.tr("{count} objects selected").format(count=count))

    def update_tool(self, tool_name: str) -> None:
        """Update the current tool display in the status bar.

        Args:
            tool_name: Name of the active tool
        """
        self.tool_label.setText(tool_name)

    def _on_import_background_image(self) -> None:
        """Handle Import Background Image action."""
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            self.tr("Import Background Image"),
            str(self._default_dialog_dir()),
            self.tr("Images (*.png *.jpg *.jpeg *.tif *.tiff *.bmp);;All Files (*)"),
        )
        if file_path:
            from open_garden_planner.core.operations import OperationRefused
            from open_garden_planner.core.tools.refusal_messages import message_for
            from open_garden_planner.ui.operations.plan_setup import (
                import_background_image,
                refusal_messages,
            )

            try:
                # The same body the agent's import_background_image runs: the image is
                # centred on the canvas, and the import is one undo step (#833).
                import_background_image(self._agent_host.op_context, file_path=file_path)
            except OperationRefused as refused:
                # An undecodable file carries the image item's own (translated) reason.
                cause = refused.__cause__
                reason = (
                    self._image_error_text(cause)
                    if refused.code == "unreadable_image" and isinstance(cause, Exception)
                    else message_for(refusal_messages(), refused)
                )
                QMessageBox.critical(
                    self,
                    self.tr("Error"),
                    self.tr("Failed to import image:\n{error}").format(error=reason),
                )
                return
            self.statusBar().showMessage(self.tr("Imported: {path}").format(path=file_path))

    @staticmethod
    def satellite_refusal_messages() -> dict[str, str]:
        """The text File > Load Satellite Background shows for each refusal of its apply
        (``network.SATELLITE_CODES``)."""
        from PyQt6.QtCore import QCoreApplication

        return {
            "invalid_image": QCoreApplication.translate(
                "GardenPlannerApp",
                "The fetched satellite picture could not be loaded; nothing changed."
            ),
            "invalid_area_size": QCoreApplication.translate(
                "GardenPlannerApp",
                "The fetched picture is larger than a plan's canvas can be; nothing "
                "changed. Choose a smaller area."
            ),
            "plan_changed": QCoreApplication.translate(
                "GardenPlannerApp",
                "Another plan was opened while the picture was fetched; nothing changed."
            ),
            "georeference_exists": QCoreApplication.translate(
                "GardenPlannerApp",
                "This plan already has a georeference; nothing changed."
            ),
        }

    def _on_load_satellite_background(self) -> None:
        """Open the embedded Google Maps picker and import the chosen area."""
        from open_garden_planner.ui.dialogs.map_picker_dialog import (
            MapPickerDialog,
        )

        api_key = self._resolved_google_maps_api_key()
        if not MapPickerDialog.is_available(api_key):
            QMessageBox.warning(
                self,
                self.tr("API key missing"),
                self.tr(
                    "Set a Google Maps API key in Preferences or "
                    "OGP_GOOGLE_MAPS_KEY in your .env file to enable "
                    "satellite background loading."
                ),
            )
            return

        # Ask BEFORE the picker fetches a billable picture: the import binds the plan's
        # georeference to it (#1041), so a plan that already has one is told first, and
        # "No" leaves the plan and the Google account exactly as they were. The answer is
        # the operation's replace_georeference, the argument an agent passes explicitly.
        # The plan the picture is for, captured BEFORE the modal question: an agent may
        # open another plan while the question is up, and that answer belongs to the old
        # plan. The picker and the apply each check the generation again.
        generation = self.canvas_scene.document_generation
        replace_georeference = False
        if self._project_manager.georeference is not None:
            answer = QMessageBox.question(
                self,
                self.tr("Update georeference?"),
                self.tr(
                    "This plan already has a georeference. Importing this satellite picture "
                    "replaces it with the picture's location. Import anyway?"
                ),
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
            replace_georeference = True
        if self.canvas_scene.document_generation != generation:
            return
        dialog = MapPickerDialog(self, api_key=api_key)
        self._active_satellite_picker = dialog
        try:
            if dialog.exec() != dialog.DialogCode.Accepted:
                return
            result = dialog.fetch_result
            if result is None:
                return
        finally:
            if self._active_satellite_picker is dialog:
                self._active_satellite_picker = None
            if self._app_close_pending:
                QTimer.singleShot(0, self.close)

        # Phase 3 of the satellite import, the operation the agent's
        # load_satellite_background applies with: the old background images go, the
        # picture comes in centred and the canvas takes its size, as ONE undo step (#834).
        # The operation also binds the plan's georeference to the picture in that same
        # step (north-locked as set_georeference(north_lock=True) stores it), for the menu
        # and the agent alike, so one Ctrl+Z brings back the old images, canvas size and
        # georeference (#1041).
        from open_garden_planner.core.operations import OperationRefused
        from open_garden_planner.services.network_fetch import encode_satellite_image
        from open_garden_planner.ui.operations.network import apply_satellite_background

        try:
            applied = apply_satellite_background(
                self._agent_host.op_context,
                image=encode_satellite_image(result),
                document_generation=generation,
                bind_georeference=True,
                replace_georeference=replace_georeference,
            )
        except OperationRefused as refused:
            from open_garden_planner.core.tools.refusal_messages import message_for

            QMessageBox.warning(
                self,
                self.tr("Satellite background"),
                message_for(self.satellite_refusal_messages(), refused),
            )
            return
        canvas_w_cm = applied["canvas_width_cm"]
        canvas_h_cm = applied["canvas_height_cm"]

        # Zoom the view to the new canvas so the user sees the whole import.
        self.canvas_view.fit_in_view()

        if result.source == "google_js_view_capture":
            self.statusBar().showMessage(
                self.tr(
                    "Loaded satellite background (captured map view, zoom {zoom}) — "
                    "canvas resized to {w_m} x {h_m}"
                ).format(
                    zoom=result.zoom,
                    w_m=length_text(canvas_w_cm),
                    h_m=length_text(canvas_h_cm),
                )
            )
        else:
            self.statusBar().showMessage(
                self.tr(
                    "Loaded satellite background ({cols}x{rows} tiles, zoom {zoom}) — "
                    "canvas resized to {w_m} x {h_m}"
                ).format(
                    cols=result.tile_grid[0],
                    rows=result.tile_grid[1],
                    zoom=result.zoom,
                    w_m=length_text(canvas_w_cm),
                    h_m=length_text(canvas_h_cm),
                )
            )

    def _on_set_location(self) -> None:
        """Handle Set Garden Location action."""
        from PyQt6.QtWidgets import QDialog

        from open_garden_planner.ui.dialogs.location_dialog import LocationDialog

        dialog = LocationDialog(self, location=self._project_manager.location)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            from open_garden_planner.core.plan_setup import location_params
            from open_garden_planner.ui.operations.plan_setup import set_garden_location

            # One undo step (#833); the dialog's answer is the operation's parameters.
            if self._run_plan_setup(set_garden_location, **location_params(dialog.location_data)):
                self.statusBar().showMessage(self.tr("Garden location updated"), 3000)

    def _on_set_georeference(self) -> None:
        """Edit the plan's georeference by hand (File menu, #1041): one undo step.

        The dialog's OK runs the ``set_georeference`` operation, the body the agent's
        ``set_georeference`` runs. The address lookup is offered only when the user turned
        it on in Preferences and a Google Maps key resolves; nothing is sent until the
        dialog's Look up button is clicked.
        """
        from PyQt6.QtWidgets import QDialog

        from open_garden_planner.app.settings import get_settings
        from open_garden_planner.core.operations import OperationRefused
        from open_garden_planner.core.tools.refusal_messages import message_for
        from open_garden_planner.ui.dialogs.georeference_dialog import GeoreferenceDialog
        from open_garden_planner.ui.operations.plan import set_georeference

        rect = self.canvas_scene.sceneRect()
        centre = (rect.center().x(), rect.center().y())
        key = self._resolved_google_maps_api_key()
        lookup_key = key if (get_settings().geocoding_enabled and key) else None
        # The plan and the georeference the dialog was opened on, captured BEFORE the modal
        # dialog: a write-enabled agent may open another plan or set its own calibration
        # while it is up, and OK must not write these values onto that (satellite picker
        # guard, same generation).
        generation = self.canvas_scene.document_generation
        opened_on = self._project_manager.georeference
        dialog = GeoreferenceDialog(
            opened_on, centre, lookup_key, self,
            op_context=self._agent_host.op_context,
        )
        values: dict[str, Any] = {}
        unchanged = True
        try:
            if dialog.exec() != QDialog.DialogCode.Accepted:
                return
            values = dialog.values()
            unchanged = dialog.is_unchanged()
        finally:
            # #986 review pattern: the dialog is not WA_DeleteOnClose and its unit spin
            # boxes stay connected to profile_changed. Do not leave a hidden responder
            # (and the lookup key and address it holds) behind after every visit.
            dialog.deleteLater()
        if (
            self.canvas_scene.document_generation != generation
            or self._project_manager.georeference != opened_on
        ):
            self._show_status_message(
                self.tr(
                    "The plan's georeference changed while the dialog was open; "
                    "nothing was saved. Open Set Georeference again."
                ),
                8000,
            )
            return
        if unchanged:
            return  # nothing edited: no re-lock to today's north, no lost calibration
        try:
            set_georeference(self._agent_host.op_context, **values)
        except OperationRefused as refused:
            if refused.code != "unchanged":
                self._show_status_message(
                    message_for(
                        {
                            "invalid_georeference": self.tr(
                                "The georeference values are not valid; nothing changed."
                            )
                        },
                        refused,
                    ),
                    6000,
                )
            return
        self._show_status_message(self.tr("Georeference set"), 3000)

    def _on_clear_georeference(self) -> None:
        """Remove the plan's georeference as one undo step (File menu).

        Runs the ``clear_georeference`` operation, the body the agent's
        ``clear_georeference`` runs (#1041, ADR-086).
        """
        from open_garden_planner.core.operations import OperationRefused
        from open_garden_planner.ui.operations.plan import clear_georeference

        if self._project_manager.georeference is None:
            return
        try:
            clear_georeference(self._agent_host.op_context)
        except OperationRefused as refused:
            logger.warning("Clear Georeference refused: %s", refused)
            return
        status_bar = self.statusBar()
        if status_bar is not None:
            status_bar.showMessage(self.tr("Georeference cleared"), 5000)

    def _on_set_north_orientation(self) -> None:
        """Handle Set North Orientation (#663): one undoable plan setting."""
        from PyQt6.QtWidgets import QDialog

        from open_garden_planner.ui.dialogs.north_orientation_dialog import (
            NorthOrientationDialog,
        )
        from open_garden_planner.ui.operations.plan_setup import set_north_orientation

        current = self._project_manager.north_angle_deg
        dialog = NorthOrientationDialog(current, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        angle = dialog.angle_deg
        # The value the dialog DISPLAYED when it opened (its one decimal and its
        # wrap at 360 applied): accepting it unchanged must not mint a command
        # for a stored 45.123 or 359.96.
        if angle == dialog.shown_angle:
            return
        # One undo step through the operation the agent's set_north_orientation runs (#826).
        if not self._run_plan_setup(set_north_orientation, angle_deg=angle):
            return
        self._show_status_message(
            self.tr("North orientation set to {angle}°").format(
                angle=format_decimal(angle, 1)
            ),
            3000,
        )

    def _on_north_angle_changed(self, angle: float) -> None:
        """Every north change — dialog, undo, load, new — reaches the solar consumers."""
        angle = float(angle)
        self.canvas_view.set_north_angle(angle)
        self._refresh_geo_readout()
        self._sun_controller.schedule_recompute()
        # The heatmap is a daily total for the old frame: refuse it. With the
        # live map on, it schedules a fresh run for the new north; otherwise the
        # shown map goes away and the toolbar says so.
        if self._live_sun_map.enabled:
            self._live_sun_map.schedule()
        else:
            self._sun_heatmap.clear()
            self._sun_toolbar.set_heatmap_active(False)
        self._workspace.north_changed()

    def _on_soil_test_requested(self, target_id: str, display_name: str) -> None:
        """Open SoilTestDialog for a bed (US-12.10a)."""
        self._open_soil_test_dialog(target_id, display_name)

    def _on_set_default_soil_test(self) -> None:
        """Open SoilTestDialog for the project-wide default (US-12.10a)."""
        self._open_soil_test_dialog("global", "")

    def _on_soil_test_badge_clicked(self, bed_id: str) -> None:
        """Open SoilTestDialog when the seasonal reminder badge is clicked (US-12.10e)."""
        self._open_soil_test_dialog(bed_id, self._lookup_bed_display_name(bed_id))

    def _lookup_bed_display_name(self, bed_id: str) -> str:
        """Return the bed's name for the dialog title, or empty string if not found."""
        from open_garden_planner.core.object_types import is_bed_type

        scene = (
            getattr(self.canvas_view, "_canvas_scene", None) or self.canvas_view.scene()
        )
        if scene is None:
            return ""
        for item in scene.items():
            if not is_bed_type(getattr(item, "object_type", None)):
                continue
            if str(getattr(item, "item_id", "")) != bed_id:
                continue
            return getattr(item, "name", "") or ""
        return ""

    def _open_soil_test_dialog(self, target_id: str, display_name: str) -> None:
        """Open the soil test dialog and write its accepted record (one undo step).

        The dialog's Save runs the writer BEFORE accepting, so a refused laboratory
        record (an out-of-range date, an empty ppm, a deleted bed) shows its translated
        text and keeps the dialog open with the entered values (#1169). A laboratory
        record runs ``record_lab_soil_test``, the body the agent's tool runs; a kit
        record keeps the shared record helper behind ``record_soil_test``.
        """
        from PyQt6.QtWidgets import QDialog

        from open_garden_planner.models.soil_test import LAB_PPM_KEYS, SoilTestRecord
        from open_garden_planner.ui.dialogs import SoilTestDialog
        from open_garden_planner.ui.operations.garden import record_lab_soil_test
        from open_garden_planner.ui.operations.records import add_soil_record

        history = self._soil_service.get_history(target_id)
        existing = history.latest
        bed_area_m2 = (
            self._lookup_bed_area_m2(target_id) if target_id != "global" else 0.0
        )
        # F6: when this dialog is for a bed (not the global target), pass the
        # global-default history so the History tab can merge those rows in
        # chronologically with a "(default)" badge.
        default_history = (
            None
            if target_id == "global"
            else self._soil_service.get_history("global")
        )

        dialog_ref: list[Any] = []

        def save_record(record: SoilTestRecord) -> bool:
            """Write one new record; ``False`` when nothing changed. A refusal raises."""
            latest_after = self._soil_service.get_history(target_id).latest
            opening_mode = (
                "lab" if (existing is not None and existing.mode == "lab") else "kit"
            )
            explicit_lab = bool(
                dialog_ref and getattr(dialog_ref[0], "explicit_lab_attempt", False)
            )
            blank = _is_blank_soil_add(record)
            # An explicit empty Lab attempt goes to the operation's validation, so the
            # missing-ppm warning is shown instead of being swallowed as a duplicate.
            if not (explicit_lab and blank):
                if _should_skip_add_after_dialog(record, latest_after):
                    return False
                if blank and not (record.mode == "lab" and opening_mode != "lab"):
                    return False
            if record.mode == "lab":
                # Routed by the STORED mode, never by the presence of ppm (#1190): the
                # dialog nulls the hidden Lab page's readings in a kit save, so a kit
                # record cannot become a laboratory one. A lab-mode record with no
                # readings is refused by the one lab operation, which validates and
                # writes mode="lab". The form carries no hidden Kit levels.
                record_lab_soil_test(
                    self._agent_host.op_context,
                    bed_id=None if target_id == "global" else target_id,
                    date=record.date,
                    ppm={
                        key: getattr(record, key)
                        for key in LAB_PPM_KEYS
                        if getattr(record, key) is not None
                    },
                    ph=record.ph,
                    n_level=record.n_level,
                    p_level=record.p_level,
                    k_level=record.k_level,
                    ca_level=record.ca_level,
                    mg_level=record.mg_level,
                    s_level=record.s_level,
                    soil_texture=record.soil_texture,
                    notes=record.notes,
                )
            else:
                # One undo step; the helper also repaints the soil overlay and refreshes
                # the mismatch borders, the reminder badges, the calendar and the Tasks tab.
                add_soil_record(self._agent_host.op_context, target_id, record)
            return True

        dialog = SoilTestDialog(
            parent=self,
            target_id=target_id,
            target_name=display_name,
            existing_latest=existing,
            existing_history=history,
            existing_default_history=default_history,
            bed_area_m2=bed_area_m2,
            project_manager=self._project_manager,
            operation_context=self._agent_host.op_context,
            save_handler=save_record,
            refusal_messages=self.lab_soil_refusal_messages(),
        )
        dialog_ref.append(dialog)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        self.statusBar().showMessage(
            self.tr("Soil test recorded") if dialog.last_save_result
            else self.tr("No changes"),
            3000,
        )

    @staticmethod
    def lab_soil_refusal_messages() -> dict[str, str]:
        """The status texts the Soil Test dialog's laboratory save shows by refusal
        code (``garden.LAB_SOIL_CODES``; #1169)."""
        from PyQt6.QtCore import QCoreApplication

        translate = QCoreApplication.translate
        return {
            "invalid_bed_id": translate(
                "GardenPlannerApp", "That bed is no longer in the plan"),
            "unknown_bed": translate(
                "GardenPlannerApp", "That bed is no longer in the plan"),
            "not_a_bed": translate(
                "GardenPlannerApp", "The object no longer holds soil"),
            "empty_ppm": translate(
                "GardenPlannerApp", "Enter at least one laboratory reading in ppm"),
            "unknown_ppm_key": translate(
                "GardenPlannerApp", "A laboratory reading is not one the dialog stores"),
            "invalid_ppm_value": translate(
                "GardenPlannerApp",
                "A laboratory reading must be a number from 0 to 100000 ppm"),
            "ppm_not_a_mapping": translate(
                "GardenPlannerApp",
                "A laboratory reading must be a number from 0 to 100000 ppm"),
            "invalid_ph": translate(
                "GardenPlannerApp", "The pH must be between 0 and 14"),
            "invalid_level": translate(
                "GardenPlannerApp", "A kit level is outside its scale"),
            "unknown_level_key": translate(
                "GardenPlannerApp", "A kit level is outside its scale"),
            "unknown_soil_texture": translate(
                "GardenPlannerApp", "The soil texture is not one the dialog offers"),
            "invalid_date": translate(
                "GardenPlannerApp", "The date is not a valid date"),
            "date_out_of_range": translate(
                "GardenPlannerApp", "The date is outside the plan's supported range"),
            "not_text": translate(
                "GardenPlannerApp", "The notes must be text"),
            "record_not_found": translate(
                "GardenPlannerApp", "That soil test is no longer in the plan"),
            "unchanged": translate(
                "GardenPlannerApp", "The soil test already has those values"),
            "empty_date": translate(
                "GardenPlannerApp", "The date is empty"),
            "date_in_future": translate(
                "GardenPlannerApp", "The date is in the future"),
            "stale_record": translate(
                "GardenPlannerApp",
                "This soil test changed while the editor was open. Close it and open the test again."),
            "lab_record": translate(
                "GardenPlannerApp", "That soil test is a laboratory record"),
            "not_lab_record": translate(
                "GardenPlannerApp", "That soil test is no longer a laboratory record"),
            "invalid_kit_reading": translate(
                "GardenPlannerApp",
                "Enter a pH or a kit level, within its scale, to save this as a kit record"),
        }

    def _on_pest_log_requested(self, target_id: str, display_name: str) -> None:
        """Open PestLogDialog for a bed/plant (US-12.7)."""
        self._open_pest_log_dialog(target_id, display_name)

    def _on_pest_logs_changed(self, _pest_logs: object) -> None:
        """Refresh the overview panel whenever pest logs change."""
        self._refresh_pest_overview()

    def _open_pest_log_dialog(self, target_id: str, display_name: str) -> None:
        """Open the pest/disease dialog and add the entry on accept (one undo step)."""
        from PyQt6.QtWidgets import QDialog

        from open_garden_planner.ui.dialogs import PestLogDialog
        from open_garden_planner.ui.operations.records import add_pest_record

        if not display_name:
            display_name = self._lookup_bed_display_name(target_id) or self._lookup_item_name(target_id)
        history = self._project_manager.get_pest_log_history(target_id)
        dialog = PestLogDialog(
            parent=self,
            target_id=target_id,
            target_name=display_name,
            existing_history=history,
            project_manager=self._project_manager,
            operation_context=self._agent_host.op_context,
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return

        if not dialog.has_new_entry:
            # User managed history (edit/delete) without adding a new entry.
            self._refresh_pest_overview()
            return

        record = dialog.result_record()
        add_pest_record(self._agent_host.op_context, target_id, record)
        self.statusBar().showMessage(self.tr("Pest/disease log recorded"), 3000)
        self._refresh_pest_overview()

    # ── Harvest log (US-C1) ───────────────────────────────────────────────────

    def _on_harvest_log_requested(self, target_id: str, display_name: str) -> None:
        """Open HarvestLogDialog for a bed/plant (US-C1)."""
        self._open_harvest_dialog(target_id, display_name)

    def _open_harvest_dialog(self, target_id: str, display_name: str) -> None:
        """Open the harvest dialog and add the entry on accept (one undo step)."""
        from PyQt6.QtWidgets import QDialog

        from open_garden_planner.ui.dialogs import HarvestLogDialog
        from open_garden_planner.ui.operations.records import add_harvest_record

        if not display_name:
            display_name = (
                self._lookup_bed_display_name(target_id)
                or self._lookup_item_name(target_id)
            )
        history = self._project_manager.get_harvest_history(target_id)
        dialog = HarvestLogDialog(
            parent=self,
            target_id=target_id,
            target_name=display_name,
            existing_history=history,
            project_manager=self._project_manager,
            operation_context=self._agent_host.op_context,
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return

        if not dialog.has_new_entry:
            # User managed history (edit/delete) without adding a new entry.
            return

        # The species is derived by the one function the agent's add_harvest_record uses.
        add_harvest_record(
            self._agent_host.op_context, target_id, dialog.result_record(), display_name
        )
        self.statusBar().showMessage(self.tr("Harvest recorded"), 3000)

    def _on_succession_plan_requested(self, bed_id: str, display_name: str) -> None:
        """Open SuccessionPlanDialog for a bed (US-12.8)."""
        self._open_succession_plan_dialog(bed_id, display_name)

    def _on_succession_plans_changed(self, _plans: object) -> None:
        """Refresh bed succession indicators whenever plans change (US-12.8)."""
        self._refresh_succession_indicators()

    def _open_succession_plan_dialog(self, bed_id: str, display_name: str) -> None:
        """Open the succession plan dialog and run ``set_succession_plan`` on accept."""
        from PyQt6.QtWidgets import QDialog

        from open_garden_planner.models.succession import SuccessionPlan
        from open_garden_planner.ui.dialogs.succession_plan_dialog import (
            SuccessionPlanDialog,
        )

        if not display_name:
            display_name = self._lookup_item_name(bed_id)

        existing_raw = self._project_manager.succession_plans.get(bed_id)
        existing_plan = SuccessionPlan.from_dict(existing_raw) if existing_raw else None

        dialog = SuccessionPlanDialog(
            parent=self,
            bed_id=bed_id,
            bed_name=display_name,
            existing_plan=existing_plan,
            frost_dates=self._project_manager.location,
            project_manager=self._project_manager,
            command_manager=self.canvas_view.command_manager,
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return

        from open_garden_planner.core.operations import OperationRefused
        from open_garden_planner.core.tools.refusal_messages import message_for
        from open_garden_planner.ui.operations.garden import set_succession_plan

        try:
            # The operation the agent's tool runs; the dialog's plan is passed as it is.
            set_succession_plan(self._agent_host.op_context, bed_id=bed_id, entries=None,
                                year=None, plan=dialog.result_plan())
        except OperationRefused as refused:
            # The bed was removed while the dialog was open (an agent's edit).
            gone = self.tr("The bed is no longer in the plan")
            self._show_status_message(message_for(
                {"invalid_bed_id": gone, "unknown_bed": gone, "not_a_bed": gone}, refused), 5000)
            return
        self._refresh_succession_indicators()
        self.statusBar().showMessage(self.tr("Succession plan saved"), 3000)

    def _refresh_succession_indicators(self) -> None:
        """Update the succession badge on every bed-capable canvas item (US-12.8).

        Builds an ordered ``[(common_name, is_current), ...]`` list for each
        bed and hands it to the mixin's ``set_succession_indicator``. Past
        entries are skipped; the current entry (if any) is marked with
        ``is_current=True`` so the badge can highlight it. Works for any
        bed shape (Rectangle/Polygon/Ellipse/Circle) since the badge is a
        graphics-item child managed in ``GardenItemMixin``.
        """
        import datetime

        from open_garden_planner.core.object_types import is_bed_type
        from open_garden_planner.models.succession import SuccessionPlan
        from open_garden_planner.ui.canvas.items.garden_item import (
            GardenItemMixin,
        )

        today = self._sim_clock.plan_date
        plans = self._project_manager.succession_plans
        scene = getattr(self.canvas_view, "_canvas_scene", None) or self.canvas_view.scene()
        if scene is None:
            return

        bed_map = {
            str(item.item_id): item
            for item in scene.items()
            if isinstance(item, GardenItemMixin) and is_bed_type(item.object_type)
        }

        for item in bed_map.values():
            item.set_succession_indicator(None)

        for bed_id, plan_dict in plans.items():
            item = bed_map.get(bed_id)
            if item is None:
                continue
            plan = SuccessionPlan.from_dict(plan_dict)
            current = plan.current_entry(today)
            lines: list[tuple[str, bool]] = []
            for entry in plan.entries_sorted():
                if not entry.end_date:
                    continue
                try:
                    end = datetime.date.fromisoformat(entry.end_date)
                except ValueError:
                    continue
                if end < today:
                    continue  # skip past entries
                lines.append((entry.common_name, entry is current))
            item.set_succession_indicator(lines or None)

    def _lookup_item_name(self, target_id: str) -> str:
        """Return the display name for any scene item (bed or plant) by id, else ''."""
        scene = (
            getattr(self.canvas_view, "_canvas_scene", None) or self.canvas_view.scene()
        )
        if scene is None:
            return ""
        for item in scene.items():
            if str(getattr(item, "item_id", "")) == target_id:
                return getattr(item, "name", "") or ""
        return ""

    # ── Garden journal (US-12.9) ──────────────────────────────────────────

    def _on_journal_note_placement(self, scene_x: float, scene_y: float) -> None:
        """Open dialog for a new pin placed at ``(scene_x, scene_y)``."""
        from PyQt6.QtWidgets import QDialog

        from open_garden_planner.core.operations import OperationRefused
        from open_garden_planner.models.journal_note import JournalNote
        from open_garden_planner.ui.dialogs.journal_note_dialog import (
            JournalNoteDialog,
        )
        from open_garden_planner.ui.operations import records

        locked = self.tr("The active layer is locked; unlock it to add a journal note")
        layer = self.canvas_scene.active_layer
        if layer is not None and layer.locked:
            # Checked BEFORE the dialog: the user types nothing that is then thrown
            # away, and no photo is copied for a note that is never added.
            bar = self.statusBar()
            if bar is not None:
                bar.showMessage(locked, 5000)
            return
        note = JournalNote(scene_x=scene_x, scene_y=scene_y)
        dialog = JournalNoteDialog(
            parent=self,
            note=note,
            project_manager=self._project_manager,
            edit_mode=False,
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            # One undo step: the pin on the active layer and its note (the operation the
            # agent's add_journal_note runs). The layer can still be locked meanwhile.
            records.add_journal_note(self._agent_host.op_context, dialog.result_note())
        except OperationRefused as refused:
            # Nothing changed, so the photos the dialog copied belong to no note.
            dialog.discard_copied_photos()
            message = (
                locked
                if refused.code == "locked_layer"
                else self.tr("The journal note could not be added; nothing changed")
            )
            self._show_status_message(message, 5000)
            return
        self.statusBar().showMessage(self.tr("Journal note added"), 3000)

    def _on_journal_note_edit(self, note_id: str) -> None:
        """Open the dialog to edit an existing journal note."""
        from PyQt6.QtWidgets import QDialog

        from open_garden_planner.core.operations import OperationRefused
        from open_garden_planner.ui.dialogs.journal_note_dialog import (
            JournalNoteDialog,
        )
        from open_garden_planner.ui.operations.records import edit_journal_note

        note = self._project_manager.get_journal_note(note_id)
        if note is None:
            return
        dialog = JournalNoteDialog(
            parent=self,
            note=note,
            project_manager=self._project_manager,
            edit_mode=True,
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        # A note deleted while the dialog was open is refused: nothing to save, and the
        # photos this dialog copied belong to no note (the note's earlier photo is kept).
        try:
            edit_journal_note(self._agent_host.op_context, dialog.result_note())
        except OperationRefused:
            dialog.discard_copied_photos()
            # Said, as the add path says it: the dialog closed as if saved.
            self._show_status_message(
                self.tr("The journal note could not be saved; nothing changed"), 5000
            )

    def _on_journal_note_delete(self, note_id: str) -> None:
        """Confirm + remove the pin and its note."""
        from PyQt6.QtWidgets import QMessageBox

        from open_garden_planner.core.operations import OperationRefused
        from open_garden_planner.ui.operations.garden import delete_journal_note

        reply = QMessageBox.question(
            self,
            self.tr("Delete journal note"),
            self.tr("Delete this journal note?"),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        try:
            delete_journal_note(self._agent_host.op_context, note_id=note_id)
        except OperationRefused as refused:
            logger.warning("Journal note delete refused: %s", refused)
            if refused.code == "pin_in_group":
                text = self.tr("This journal pin is part of a group; ungroup it first")
            elif refused.code == "locked_layer":
                text = self.tr("This journal pin is on a locked layer; unlock the layer first")
            else:
                return
            self._show_status_message(text, 5000)

    def _journal_note_commands_for(self, note_ids: list[str]) -> list[Any]:
        """Build (but do not execute) the ProjectData-linked delete commands.

        The canvas view wraps these with the item delete in one compound, so a grouped pin
        and its note undo together (the builder lives in ``ui/operations/records.py``).
        """
        from open_garden_planner.ui.operations.records import journal_delete_commands

        return journal_delete_commands(self._agent_host.op_context, note_ids)

    def _on_journal_note_activated(self, note_id: str) -> None:
        """Sidebar double-click → centre viewport on pin + open editor."""
        self.canvas_view.focus_on_journal_pin(note_id)
        self._on_journal_note_edit(note_id)

    def _on_garden_journal_notes_changed(self, notes: object) -> None:
        """Refresh the sidebar panel when notes change (added / edited / removed)."""
        panel = getattr(self, "journal_panel", None)
        if panel is None or not isinstance(notes, dict):
            return
        panel.refresh(notes)

    def _refresh_pest_overview(self) -> None:
        """Rebuild the Active Pest/Disease Issues panel (US-12.7)."""
        panel = getattr(self, "pest_overview_panel", None)
        if panel is None:
            return
        items_by_id: dict[str, str] = {}
        scene = (
            getattr(self.canvas_view, "_canvas_scene", None)
            or self.canvas_view.scene()
        )
        if scene is not None:
            for item in scene.items():
                iid = getattr(item, "item_id", None)
                if iid is None:
                    continue
                name = getattr(item, "name", "") or ""
                if name:
                    items_by_id[str(iid)] = name
        panel.refresh(self._project_manager.pest_logs, items_by_id)

    def _lookup_bed_area_m2(self, target_id: str) -> float:
        """Return the area of the bed identified by ``target_id`` in m².

        Returns 0.0 when the bed is not found, when its shape isn't supported by
        ``calculate_area_and_perimeter`` (e.g. EllipseItem — pre-existing gap),
        or when the canvas scene isn't available.
        """
        from open_garden_planner.core.measurements import (
            calculate_area_and_perimeter,
        )
        from open_garden_planner.core.object_types import is_bed_type

        scene = getattr(self.canvas_view, "_canvas_scene", None) or self.canvas_view.scene()
        if scene is None:
            return 0.0
        for item in scene.items():
            if not is_bed_type(getattr(item, "object_type", None)):
                continue
            if str(getattr(item, "item_id", "")) != target_id:
                continue
            result = calculate_area_and_perimeter(item)
            if result is None:
                return 0.0
            area_cm2, _ = result
            return area_cm2 / 10_000.0
        return 0.0

    def _on_amendment_plan(self) -> None:
        """Open the cross-bed Amendment Plan dialog (US-12.10c)."""
        from open_garden_planner.ui.dialogs import AmendmentPlanDialog

        scene = (
            getattr(self.canvas_view, "_canvas_scene", None)
            or self.canvas_view.scene()
        )
        dialog = AmendmentPlanDialog(
            parent=self,
            canvas_scene=scene,
            soil_service=self._soil_service,
            on_add_to_shopping_list=self._on_shopping_list,
            project_manager=self._project_manager,
            operation_context=self._agent_host.op_context,
        )
        dialog.exec()

    def _on_shopping_list(self) -> None:
        """Open the Shopping List dialog (US-12.6)."""
        from open_garden_planner.services.shopping_list_service import (
            ShoppingListService,
        )
        from open_garden_planner.ui.dialogs import ShoppingListDialog

        scene = (
            getattr(self.canvas_view, "_canvas_scene", None)
            or self.canvas_view.scene()
        )
        service = ShoppingListService(
            scene=scene,
            soil_service=self._soil_service,
            project_manager=self._project_manager,
        )
        dialog = ShoppingListDialog(
            service=service, parent=self, operation_context=self._agent_host.op_context
        )
        dialog.exec()

    def _on_location_changed(self, location: object) -> None:
        """Update the location label and the session's plant region."""
        from open_garden_planner.core.plant_regions import region_of
        from open_garden_planner.ui.plant_region_state import plant_region_state

        plant_region_state.set_plan_region(region_of(location))
        place = plan_place(location)
        if place is None:
            self.location_label.setText(self.tr("No location set"))
            self.location_label.setToolTip(
                self.tr("Garden GPS location — use File > Set Garden Location to configure")
            )
        else:
            lat, lon = place
            lat_dir = "N" if lat >= 0 else "S"
            lon_dir = "E" if lon >= 0 else "W"
            lat_str = f"{format_decimal(abs(lat), 4)}°{lat_dir}"
            lon_str = f"{format_decimal(abs(lon), 4)}°{lon_dir}"
            self.location_label.setText(f"{lat_str}{list_separator()}{lon_str}")
            loc = location if isinstance(location, Mapping) else {}
            frost = loc.get("frost_dates", {}) or {}
            zone = frost.get("hardiness_zone", "") if isinstance(frost, Mapping) else ""
            tip = self.tr("Latitude: {lat}, Longitude: {lon}").format(
                lat=format_trimmed(lat, 6), lon=format_trimmed(lon, 6))
            if zone:
                tip += f"\n{self.tr('Zone')}: {zone}"
            spring = frost.get("last_spring_frost", "") if isinstance(frost, Mapping) else ""
            fall = frost.get("first_fall_frost", "") if isinstance(frost, Mapping) else ""
            if spring:
                tip += f"\n{self.tr('Last spring frost')}: {spring}"
            if fall:
                tip += f"\n{self.tr('First fall frost')}: {fall}"
            self.location_label.setToolTip(tip)

    def _on_crop_rotation_changed(self, rotation_data: object) -> None:
        """Update the crop rotation service when project data changes (US-10.6).

        Deserialization is guarded because this runs inside a Qt signal handler:
        a single malformed record in ``.ogp`` (``PlantingRecord.from_dict`` reads
        ``data["year"]`` as a required key) used to raise a ``KeyError`` straight
        out of the slot, which in a signal handler means an exception inside the
        event loop rather than a reportable error. Per-record tolerance keeps the
        readable rows and drops only the broken one, matching
        ``ui.operations.garden.rotation_avoid_families``.
        """
        from open_garden_planner.ui.operations.plan_data import crop_rotation_history

        self._crop_rotation_service.history = crop_rotation_history(rotation_data)
        self._update_bed_rotation_indicators()

    def _on_season_changed(self, year: object) -> None:
        """Update the season label in the status bar (US-10.7)."""
        if year is None:
            self.season_label.setText(self.tr("Season: —"))
            self.season_label.setToolTip(
                self.tr("Current season year — use File > Manage Seasons to configure")
            )
        else:
            self.season_label.setText(self.tr("Season: {year}").format(year=year))
            self.season_label.setToolTip(
                self.tr("Season {year} — use File > Manage Seasons to manage seasons").format(year=year)
            )

    def _on_manage_seasons(self) -> None:
        """Open the Season Manager dialog (US-10.7)."""
        from open_garden_planner.ui.dialogs.season_manager_dialog import SeasonManagerDialog

        dialog = SeasonManagerDialog(self._project_manager, self)
        if dialog.exec() != SeasonManagerDialog.DialogCode.Accepted:
            return

        action = dialog.action
        if action == "open":
            path = dialog.open_season_path
            if path:
                if not self._confirm_discard_changes():
                    return
                self._open_project_file(str(path))

        elif action == "create":
            path = dialog.new_season_path
            year = dialog.new_season_year
            keep_plants = dialog.new_season_keep_plants
            if path is None or year is None:
                return
            from open_garden_planner.core.operations import OperationRefused
            from open_garden_planner.core.tools.refusal_messages import message_for
            from open_garden_planner.ui.operations.plan_setup import (
                create_season,
                refusal_messages,
            )

            try:
                # The same body the agent's create_season runs. The dialog's save box
                # has already asked about overwriting, so overwrite=True (#833).
                create_season(
                    self._agent_host.op_context,
                    year=year,
                    file_path=str(path.with_suffix(".ogp")),
                    keep_plants=keep_plants,
                    overwrite=True,
                )
            except OperationRefused as refused:
                from PyQt6.QtWidgets import QMessageBox

                # A failed write keeps the plan error's own translated explanation.
                cause = refused.__cause__
                reason = (
                    self._plan_error_message(cause, for_save=True)
                    if refused.code == "write_failed" and isinstance(cause, Exception)
                    else message_for(refusal_messages(), refused)
                )
                QMessageBox.critical(
                    self,
                    self.tr("Error"),
                    self.tr("Failed to create season file:\n{error}").format(error=reason),
                )
                return

            # Ask user whether to open the new season now
            from PyQt6.QtWidgets import QMessageBox
            reply = QMessageBox.question(
                self,
                self.tr("New Season Created"),
                self.tr(
                    "Season {year} has been created.\n\nOpen the new season now?"
                ).format(year=year),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if reply == QMessageBox.StandardButton.Yes:
                if not self._confirm_discard_changes():
                    return
                self._open_project_file(str(path))

    def _on_toggle_compare_overlay(self, checked: bool) -> None:
        """Show or hide the previous-season compare overlay (US-10.7)."""
        self._run_set_view_state(previous_season=bool(checked))

    def _load_compare_overlay_from_previous_season(self) -> None:
        """Load the most recent linked season as a compare overlay (US-10.7).

        Called after a project is loaded if linked_seasons is non-empty.
        """
        linked = self._project_manager.linked_seasons
        if not linked:
            self._compare_overlay_action.setEnabled(False)
            self.canvas_scene.clear_compare_overlay()
            return

        current_file = self._project_manager.current_file
        # Use the most recent previous season (highest year that exists)
        current_year = self._project_manager.season_year or 0
        candidates = [s for s in linked if s.get("year", 0) < current_year]
        if not candidates:
            candidates = linked  # Fall back to any linked season

        target = max(candidates, key=lambda s: s.get("year", 0))
        file_str = target.get("file", "")
        if current_file and file_str and not Path(file_str).is_absolute():
            resolved = current_file.parent / file_str
        else:
            resolved = Path(file_str) if file_str else None

        if resolved is None or not resolved.exists():
            self._compare_overlay_action.setEnabled(False)
            self.canvas_scene.clear_compare_overlay()
            return

        try:
            objects = self._project_manager.load_season_objects(resolved)
            self.canvas_scene.set_compare_overlay(objects)
            self._compare_overlay_action.setEnabled(True)
            self._compare_overlay_action.setToolTip(
                self.tr("Overlay {year} season plants (ghosted)").format(
                    year=target.get("year", "?")
                )
            )
        except Exception:
            self._compare_overlay_action.setEnabled(False)
            self.canvas_scene.clear_compare_overlay()

    def _update_bed_rotation_indicators(self) -> None:
        """Update visual rotation status indicators on all bed items (US-10.6)."""
        from open_garden_planner.services.crop_rotation_service import RotationStatus

        try:
            for item in self.canvas_scene.items():
                if self._is_bed_item(item):
                    area_id = str(item.item_id)
                    rec = self._crop_rotation_service.get_recommendation(area_id)
                    status_str = rec.status.value if rec.status != RotationStatus.UNKNOWN else None
                    item.set_rotation_status(status_str)
        except RuntimeError:
            pass

    def _on_tab_changed(self, index: int) -> None:
        """Refresh tab views when they become active."""
        self._mode_switch_holder.setVisible(index == 0)
        if index == 1:
            self.calendar_view.refresh()
        elif index == 2:
            self.seed_inventory_view.refresh()
        elif index == self._tab_widget.indexOf(self.tasks_view):
            self.tasks_view.refresh()
        elif index == self._tab_widget.indexOf(self.harvest_view):
            self.harvest_view.refresh()

    def _is_forecast_wanted(self) -> bool:
        """Check whether any subscriber currently requires weather forecast data (#693)."""
        from open_garden_planner.core.scene3d.weather import TODAY
        if hasattr(self, "_workspace") and getattr(self._workspace.living, "_weather", None) == TODAY:
            return True
        return bool(
            hasattr(self, "calendar_view")
            and self.calendar_view is not None
            and self.calendar_view.isVisible()
        )

    def _on_location_changed_for_forecast(self, location: object) -> None:
        """Forward location changes to ForecastHolder (ADR-070 addendum, #693)."""
        loc = location if isinstance(location, dict) else getattr(self._project_manager, "location", None)
        place = plan_place(loc)
        if hasattr(self, "_forecast_holder") and self._forecast_holder is not None:
            if place is not None:
                self._forecast_holder.set_location(*place)
            else:
                self._forecast_holder.set_location(None, None)
            if self._is_forecast_wanted():
                self._forecast_holder.request_forecast(force=False)

    def _on_frost_alert_ready(self, count: int, max_severity: str) -> None:
        """Update the frost alert corner badge (themed icon, re-applied on
        theme switch via ``refresh_theme_icons`` — #310)."""
        self._frost_badge_state = (count, max_severity)
        if count == 0:
            self._frost_badge.hide()
            return
        bg = theme_color("error") if max_severity == "red" else theme_color("warning")
        text = theme_color("on_status")
        icon = get_icon("frost" if max_severity == "red" else "warning", color=text)
        if icon is not None:
            self._frost_badge.setIcon(icon)
        label = self.tr("frost alert") if count == 1 else self.tr("frost alerts")
        self._frost_badge.setText(f" {count} {label}  ")
        self._frost_badge.setStyleSheet(
            f"QPushButton {{ background: {bg}; color: {text}; font-weight: bold;"
            "  border-radius: 4px; padding: 2px 6px; }"
            f"QPushButton:hover {{ border: 1px solid {text}; }}"
        )
        self._frost_badge.show()

    def _on_highlight_species(self, species_key: str) -> None:
        """Switch to Garden Plan tab and select all items matching species_key."""
        if species_key.startswith("frost_items:"):
            ids = set(species_key[len("frost_items:"):].split(","))
            self._tab_widget.setCurrentIndex(0)
            def _do_select(ids: set = ids) -> None:
                self.canvas_scene.clearSelection()
                first = None
                for item in self.canvas_scene.items():
                    if hasattr(item, "item_id") and str(item.item_id) in ids:
                        item.setSelected(True)
                        if first is None:
                            first = item
                if first is not None:
                    self.canvas_view.centerOn(first)
            QTimer.singleShot(0, _do_select)
            return

        # Harvest dashboard rows for an unkeyed target (a bed, or a species-less
        # plant) carry a ``target:<uuid>`` key — select that one item by id.
        if species_key.startswith("target:"):
            self._select_items_by_id({species_key[len("target:"):]})
            return

        from open_garden_planner.models.plant_data import species_key as _species_key

        self._tab_widget.setCurrentIndex(0)
        self.canvas_scene.clearSelection()
        # The signal carries a canonical species_key (ADR-016: source_id →
        # scientific → common, lowercased) — emitted identically by the planting
        # calendar, Tasks tab and Harvest tab. Match on the same canonical key on
        # both sides; comparing against the raw-cased display name never matched.
        first = None
        for item in self.canvas_scene.items():
            if not hasattr(item, "metadata") or not item.metadata:
                continue
            ps_dict = item.metadata.get("plant_species")
            if not ps_dict:
                continue
            try:
                if _species_key(ps_dict) == species_key:
                    item.setSelected(True)
                    if first is None:
                        first = item
            except Exception:
                continue
        if first is not None:
            self.canvas_view.centerOn(first)

    def _select_items_by_id(self, ids: set[str]) -> None:
        """Switch to Garden Plan and select/center the items with these UUIDs."""
        self._tab_widget.setCurrentIndex(0)

        def _do_select() -> None:
            self.canvas_scene.clearSelection()
            first = None
            for item in self.canvas_scene.items():
                if hasattr(item, "item_id") and str(item.item_id) in ids:
                    item.setSelected(True)
                    if first is None:
                        first = item
            if first is not None:
                self.canvas_view.centerOn(first)

        QTimer.singleShot(0, _do_select)

    def _on_navigate_to_bed(self, bed_id: str) -> None:
        """Navigate to a single bed from a task (US-C2)."""
        self._select_items_by_id({bed_id})

    def _on_navigate_to_items(self, ids: object) -> None:
        """Navigate to a set of items from a task (US-C2, e.g. frost-affected)."""
        self._select_items_by_id({str(i) for i in (ids or [])})
