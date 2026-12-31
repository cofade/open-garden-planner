"""Preferences dialog for application settings."""

import contextlib
import logging
import os
import threading
from concurrent.futures import Future, InvalidStateError
from typing import Any

from PyQt6.QtCore import QSignalBlocker, Qt, QTimer, QUrl
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from open_garden_planner.core.unit_preference import UnitPreset, UnitProfile
from open_garden_planner.core.units import UnitSystem
from open_garden_planner.ui.assistant.preferences import AssistantPreferences
from open_garden_planner.ui.operations.binding import bind_signal
from open_garden_planner.ui.widgets.unit_spin_box import TemperatureSpinBox

logger = logging.getLogger(__name__)


class _PasswordLineEdit(QWidget):
    """A line edit with a show/hide toggle button for password-style input."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)

        self._line_edit = QLineEdit()
        self._line_edit.setEchoMode(QLineEdit.EchoMode.Password)
        layout.addWidget(self._line_edit)

        self._toggle_btn = QPushButton(self.tr("Show"))
        self._toggle_btn.setFixedWidth(60)
        self._toggle_btn.setCheckable(True)
        bind_signal(
            self._toggle_btn.toggled,
            self._on_toggle,
            view_only="Shows or hides the typed key.",
        )
        layout.addWidget(self._toggle_btn)

    def _on_toggle(self, checked: bool) -> None:
        if checked:
            self._line_edit.setEchoMode(QLineEdit.EchoMode.Normal)
            self._toggle_btn.setText(self.tr("Hide"))
        else:
            self._line_edit.setEchoMode(QLineEdit.EchoMode.Password)
            self._toggle_btn.setText(self.tr("Show"))

    def text(self) -> str:
        return self._line_edit.text()

    def setText(self, text: str) -> None:
        self._line_edit.setText(text)

    def setPlaceholderText(self, text: str) -> None:
        self._line_edit.setPlaceholderText(text)


class PreferencesDialog(QDialog):
    """Tabbed application preferences dialog (General, Weather, Online services,
    Agent API, 3D View and Assistant; #986).
    """

    def __init__(
        self, parent: QWidget | None = None, *, operation_context: Any = None
    ) -> None:
        super().__init__(parent)
        # #1177 P2 #15: an API test is a network call (up to 10 s). It runs on a
        # daemon thread and a timer polls it, so the dialog never freezes.
        self._api_test_future: Future[bool] | None = None
        self._api_test_client_name = ""
        self._api_test_timer = QTimer(self)
        self._api_test_timer.setInterval(100)
        self._api_test_timer.timeout.connect(self._poll_api_test)
        self.finished.connect(self._finish_api_test)
        #: The app's operation context; the unit choice is saved through
        #: ``set_app_setting`` with it (#826). None: the app's, found through the parent.
        self._operation_context = operation_context
        self.setWindowTitle(self.tr("Preferences"))
        self.setMinimumSize(600, 400)
        self._setup_ui()
        self._load_settings()
        self._resize_to_content()

    def _setup_ui(self) -> None:
        outer_layout = QVBoxLayout(self)
        outer_layout.setSpacing(12)

        # #986: one long form became tabs. Each tab keeps its own scroll area so a
        # laptop-height window never squeezes a control below its minimum height
        # (#569), and Save / Cancel stay outside every viewport.
        self._tabs = QTabWidget()
        self._tabs.setDocumentMode(True)
        outer_layout.addWidget(self._tabs, 1)

        def add_tab(title: str) -> QVBoxLayout:
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QFrame.Shape.NoFrame)
            scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            content = QWidget()
            page = QVBoxLayout(content)
            page.setContentsMargins(0, 0, 0, 0)
            page.setSpacing(16)
            scroll.setWidget(content)
            self._tabs.addTab(scroll, title)
            return page

        general = add_tab(self.tr("General"))
        weather_tab = add_tab(self.tr("Weather"))
        online = add_tab(self.tr("Online services"))
        agent_tab = add_tab(self.tr("Agent API"))
        view3d_tab = add_tab(self.tr("3D View"))
        self._assistant_index = self._tabs.count()
        assistant_tab = add_tab(self.tr("Assistant"))
        self.assistant = AssistantPreferences()
        assistant_tab.addWidget(self.assistant)
        assistant_tab.addStretch()

        # Info label (Online services)
        info_label = QLabel(
            self.tr(
                "Configure API keys for online services below. "
                "Keys are stored locally in your user settings and are never "
                "included in garden plans or the installer. "
                "Environment variables (.env) are used as fallback."
            )
        )
        info_label.setWordWrap(True)
        online.addWidget(info_label)

        # --- Trefle ---
        trefle_group = QGroupBox(self.tr("Trefle (trefle.io)"))
        trefle_layout = QFormLayout(trefle_group)

        self._trefle_token = _PasswordLineEdit()
        self._trefle_token.setPlaceholderText(self.tr("Enter Trefle API token..."))
        trefle_layout.addRow(self.tr("API Token:"), self._trefle_token)

        trefle_links = QHBoxLayout()
        trefle_signup = QPushButton(self.tr("Get API Key"))
        trefle_signup.setToolTip("https://trefle.io/users/sign_up")
        bind_signal(
            trefle_signup.clicked,
            lambda: QDesktopServices.openUrl(QUrl("https://trefle.io/users/sign_up")),
            view_only="Opens the provider's sign-up page in the browser.",
        )
        trefle_test = QPushButton(self.tr("Test"))
        bind_signal(
            trefle_test.clicked,
            lambda: self._test_api("trefle"),
            view_only="Tests the typed key against the provider; nothing is saved.",
        )
        trefle_links.addWidget(trefle_signup)
        trefle_links.addWidget(trefle_test)
        trefle_links.addStretch()
        trefle_layout.addRow("", trefle_links)

        online.addWidget(trefle_group)

        # --- Perenual ---
        perenual_group = QGroupBox(self.tr("Perenual (perenual.com)"))
        perenual_layout = QFormLayout(perenual_group)

        self._perenual_key = _PasswordLineEdit()
        self._perenual_key.setPlaceholderText(self.tr("Enter Perenual API key..."))
        perenual_layout.addRow(self.tr("API Key:"), self._perenual_key)

        perenual_links = QHBoxLayout()
        perenual_signup = QPushButton(self.tr("Get API Key"))
        perenual_signup.setToolTip("https://perenual.com/docs/api")
        bind_signal(
            perenual_signup.clicked,
            lambda: QDesktopServices.openUrl(QUrl("https://perenual.com/docs/api")),
            view_only="Opens the provider's sign-up page in the browser.",
        )
        perenual_test = QPushButton(self.tr("Test"))
        bind_signal(
            perenual_test.clicked,
            lambda: self._test_api("perenual"),
            view_only="Tests the typed key against the provider; nothing is saved.",
        )
        perenual_links.addWidget(perenual_signup)
        perenual_links.addWidget(perenual_test)
        perenual_links.addStretch()
        perenual_layout.addRow("", perenual_links)

        online.addWidget(perenual_group)

        # --- Permapeople ---
        permapeople_group = QGroupBox(self.tr("Permapeople (permapeople.org)"))
        permapeople_layout = QFormLayout(permapeople_group)

        self._permapeople_key_id = _PasswordLineEdit()
        self._permapeople_key_id.setPlaceholderText(self.tr("Enter Key ID..."))
        permapeople_layout.addRow(self.tr("Key ID:"), self._permapeople_key_id)

        self._permapeople_key_secret = _PasswordLineEdit()
        self._permapeople_key_secret.setPlaceholderText(self.tr("Enter Key Secret..."))
        permapeople_layout.addRow(self.tr("Key Secret:"), self._permapeople_key_secret)

        permapeople_links = QHBoxLayout()
        permapeople_signup = QPushButton(self.tr("Get API Key"))
        permapeople_signup.setToolTip("https://permapeople.org/knowledgebase/api-docs.html")
        bind_signal(
            permapeople_signup.clicked,
            lambda: QDesktopServices.openUrl(
                QUrl("https://permapeople.org/knowledgebase/api-docs.html")
            ),
            view_only="Opens the provider's sign-up page in the browser.",
        )
        permapeople_test = QPushButton(self.tr("Test"))
        bind_signal(
            permapeople_test.clicked,
            lambda: self._test_api("permapeople"),
            view_only="Tests the typed key against the provider; nothing is saved.",
        )
        permapeople_links.addWidget(permapeople_signup)
        permapeople_links.addWidget(permapeople_test)
        permapeople_links.addStretch()
        permapeople_layout.addRow("", permapeople_links)

        online.addWidget(permapeople_group)

        # --- Google Maps satellite background ---
        google_maps_group = QGroupBox(self.tr("Google Maps"))
        google_maps_layout = QFormLayout(google_maps_group)

        self._google_maps_key = _PasswordLineEdit()
        self._google_maps_key.setPlaceholderText(
            self.tr("Enter Google Maps API key...")
        )
        google_maps_layout.addRow(self.tr("API Key:"), self._google_maps_key)

        google_maps_note = QLabel(
            self.tr(
                "Used for Load Satellite Background. The key is stored only in "
                "your local user settings and is never included in plans or "
                "the installer."
            )
        )
        google_maps_note.setWordWrap(True)
        google_maps_layout.addRow("", google_maps_note)

        self._geocoding_check = QCheckBox(
            self.tr("Allow address lookup in Set Georeference (Google Geocoding)")
        )
        self._geocoding_check.setToolTip(
            self.tr(
                "Off by default. When on, the Look up button in Set Georeference sends "
                "the address you type to Google, with your API key. Nothing is sent "
                "until you click it."
            )
        )
        google_maps_layout.addRow("", self._geocoding_check)

        online.addWidget(google_maps_group)

        # --- Weather (US-12.2) ---
        weather_group = QGroupBox(self.tr("Weather"))
        weather_layout = QFormLayout(weather_group)

        self._frost_orange_spin = TemperatureSpinBox()
        self._frost_orange_spin.setRange(-30.0, 10.0)
        self._frost_orange_spin.setSingleStep(0.5)
        self._frost_orange_spin.setDecimals(1)
        self._frost_orange_spin.setSuffix(" °C")
        self._frost_orange_spin.setToolTip(
            self.tr("Temperature at or below which half-hardy plants are at risk")
        )
        weather_layout.addRow(self.tr("Orange warning threshold:"), self._frost_orange_spin)

        self._frost_red_spin = TemperatureSpinBox()
        self._frost_red_spin.setRange(-30.0, 10.0)
        self._frost_red_spin.setSingleStep(0.5)
        self._frost_red_spin.setDecimals(1)
        self._frost_red_spin.setSuffix(" °C")
        self._frost_red_spin.setToolTip(
            self.tr("Temperature at or below which tender plants are at risk")
        )
        weather_layout.addRow(self.tr("Red alert threshold:"), self._frost_red_spin)

        weather_tab.addWidget(weather_group)

        # --- Tasks (US-C2) ---
        tasks_group = QGroupBox(self.tr("Tasks"))
        tasks_layout = QFormLayout(tasks_group)

        self._notify_overdue_check = QCheckBox(
            self.tr("Notify about overdue tasks on startup")
        )
        self._notify_overdue_check.setToolTip(
            self.tr(
                "Show a reminder on startup when the open project has overdue tasks"
            )
        )
        tasks_layout.addRow(self._notify_overdue_check)

        general.addWidget(tasks_group)

        units_group = QGroupBox(self.tr("Units"))
        units_layout = QFormLayout(units_group)

        def quantity_combo() -> QComboBox:
            combo = QComboBox()
            combo.addItem(self.tr("Metric"), "metric")
            combo.addItem(self.tr("Imperial (US)"), "imperial")
            return combo

        self._unit_preset_combo = QComboBox()
        for preset, label in (
            ("metric", self.tr("Metric")),
            ("imperial", self.tr("Imperial (US)")),
            ("canada_mixed", self.tr("Canada (mixed)")),
            ("custom", self.tr("Custom")),
        ):
            self._unit_preset_combo.addItem(label, preset)
        self._unit_preset_combo.setToolTip(
            self.tr(
                "Canada (mixed) is provisional: lengths and areas in feet and inches, "
                "weather and harvest in metric units. Change any row to make it Custom."
            )
        )
        bind_signal(
            self._unit_preset_combo.currentIndexChanged,
            self._on_unit_preset_changed,
            view_only="Fills the dialog's unit fields from a preset; Save writes them.",
        )
        units_layout.addRow(self.tr("Preset:"), self._unit_preset_combo)

        self._unit_system_combo = quantity_combo()  # length; kept for the old API
        self._unit_area_combo = quantity_combo()
        self._unit_volume_combo = quantity_combo()
        self._unit_temperature_combo = quantity_combo()
        self._unit_precipitation_combo = quantity_combo()
        self._unit_mass_combo = quantity_combo()
        for label, combo in (
            (self.tr("Length:"), self._unit_system_combo),
            (self.tr("Area:"), self._unit_area_combo),
            (self.tr("Volume:"), self._unit_volume_combo),
            (self.tr("Temperature:"), self._unit_temperature_combo),
            (self.tr("Precipitation:"), self._unit_precipitation_combo),
            (self.tr("Harvest mass:"), self._unit_mass_combo),
        ):
            bind_signal(
                combo.currentIndexChanged,
                self._on_unit_quantity_changed,
                view_only="Shows the preset that matches the dialog's unit fields; Save writes them.",
            )
            units_layout.addRow(label, combo)
        general.addWidget(units_group)

        # --- Canvas (#321): touch gestures ---
        canvas_group = QGroupBox(self.tr("Canvas"))
        canvas_layout = QFormLayout(canvas_group)

        self._touch_gestures_check = QCheckBox(
            self.tr("Enable touch gestures (pinch to zoom, two-finger pan)")
        )
        self._touch_gestures_check.setToolTip(
            self.tr(
                "On a touch screen, pinch with two fingers to zoom the plan and "
                "drag two fingers to move it. A single finger still selects and "
                "moves objects as a mouse does."
            )
        )
        canvas_layout.addRow(self._touch_gestures_check)

        general.addWidget(canvas_group)

        # --- Agent API (US-D1.1) ---
        from open_garden_planner.app.settings import AppSettings

        agent_group = QGroupBox(self.tr("Agent API"))
        agent_layout = QFormLayout(agent_group)

        self._agent_api_check = QCheckBox(
            self.tr("Enable Agent API (local MCP server)")
        )
        self._agent_api_check.setToolTip(
            self.tr(
                "Run a local MCP server so AI assistants can read this garden "
                "plan. Binds to 127.0.0.1 (this computer) only. Editing stays "
                "off unless you enable it below."
            )
        )
        self._agent_api_check.toggled.connect(self._on_agent_api_toggled)
        agent_layout.addRow(self._agent_api_check)

        self._agent_api_port_spin = QSpinBox()
        self._agent_api_port_spin.setRange(
            AppSettings.MIN_AGENT_API_PORT, AppSettings.MAX_AGENT_API_PORT
        )
        bind_signal(
            self._agent_api_port_spin.valueChanged,
            self._update_agent_api_url,
            view_only="Shows the server address for the typed port; Save writes it.",
        )
        agent_layout.addRow(self.tr("Port:"), self._agent_api_port_spin)

        self._agent_api_url_label = QLabel()
        self._agent_api_url_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        agent_layout.addRow(self.tr("Server URL:"), self._agent_api_url_label)

        self._agent_api_connect_btn = QPushButton(self.tr("Connect AI Assistant…"))
        self._agent_api_connect_btn.setToolTip(
            self.tr("Show this URL and help register it with an AI assistant")
        )
        bind_signal(
            self._agent_api_connect_btn.clicked,
            self._on_connect_ai_assistant,
            view_only="Opens the Connect AI Assistant window; its own buttons are separate entries.",
        )
        agent_layout.addRow("", self._agent_api_connect_btn)

        # --- Agent API writes (US-D2.0) ---
        self._agent_api_writes_check = QCheckBox(
            self.tr("Allow AI assistants to edit the plan")
        )
        self._agent_api_writes_check.setToolTip(
            self.tr(
                "Let connected assistants edit the plan (move, add and delete "
                "objects), save the project and write export files (PDF, DXF, "
                "CSV). Each plan edit is a single undo step. Requires the token "
                "below; off by default."
            )
        )
        self._agent_api_writes_check.toggled.connect(self._on_agent_api_writes_toggled)
        agent_layout.addRow(self._agent_api_writes_check)

        self._agent_api_token_edit = QLineEdit()
        self._agent_api_token_edit.setReadOnly(True)
        self._agent_api_token_edit.setToolTip(
            self.tr(
                "The access token an assistant must present to edit the plan. "
                '"Connect AI Assistant…" hands it to the client for you.'
            )
        )
        token_row = QHBoxLayout()
        token_row.addWidget(self._agent_api_token_edit, 1)
        self._agent_api_token_copy_btn = QPushButton(self.tr("Copy"))
        bind_signal(
            self._agent_api_token_copy_btn.clicked,
            self._on_copy_agent_api_token,
            view_only="Copies the token to the clipboard.",
        )
        token_row.addWidget(self._agent_api_token_copy_btn)
        self._agent_api_token_regen_btn = QPushButton(self.tr("Regenerate"))
        self._agent_api_token_regen_btn.setToolTip(
            self.tr("Replace the token; assistants using the old one must reconnect.")
        )
        self._agent_api_token_regen_btn.clicked.connect(self._on_regenerate_agent_api_token)
        token_row.addWidget(self._agent_api_token_regen_btn)
        token_widget = QWidget()
        token_widget.setLayout(token_row)
        agent_layout.addRow(self.tr("Access token:"), token_widget)

        self._agent_api_token_pending_note = QLabel(
            self.tr(
                "The running server still uses the previous token until you "
                "click Save — copying now won't work for a client yet."
            )
        )
        self._agent_api_token_pending_note.setWordWrap(True)
        self._agent_api_token_pending_note.setVisible(False)
        agent_layout.addRow("", self._agent_api_token_pending_note)

        agent_tab.addWidget(agent_group)

        # --- 3D view (Phase 17 L1.4): quality and the animation policy ---
        view3d_group = QGroupBox(self.tr("3D View"))
        view3d_layout = QFormLayout(view3d_group)

        self._view3d_quality_combo = QComboBox()
        for key, label in (
            ("auto", self.tr("Automatic")),
            ("low", self.tr("Low")),
            ("medium", self.tr("Medium")),
            ("high", self.tr("High")),
            ("ultra", self.tr("Ultra")),
        ):
            self._view3d_quality_combo.addItem(label, key)
        self._view3d_quality_combo.setToolTip(
            self.tr(
                "How detailed the 3D view is drawn. Automatic picks a level from "
                "the frame rate it measures on this computer."
            )
        )
        view3d_layout.addRow(self.tr("Quality:"), self._view3d_quality_combo)

        # Phase 17 L7 (#391): the atmosphere sky (Qt 6.12's SkyMaterial) is an opt-in
        self._view3d_sky_combo = QComboBox()
        for key, label in (
            ("painted", self.tr("Painted")),
            ("atmosphere", self.tr("Atmosphere with clouds")),
        ):
            self._view3d_sky_combo.addItem(label, key)
        self._view3d_sky_combo.setToolTip(
            self.tr(
                "Painted: the soft painted sky. Atmosphere with clouds: a physically "
                "based sky with volumetric clouds by day, which costs more on the "
                "graphics card. The sun, the shadows and the night are the same in both."
            )
        )
        view3d_layout.addRow(self.tr("Sky:"), self._view3d_sky_combo)

        self._view3d_reduced_motion_check = QCheckBox(
            self.tr("Reduce motion in the 3D view")
        )
        self._view3d_reduced_motion_check.setToolTip(
            self.tr(
                "Keep leaves and grass still instead of swaying in the wind. "
                "The operating system's animation-effects setting also stops the wind."
            )
        )
        view3d_layout.addRow(self._view3d_reduced_motion_check)

        view3d_tab.addWidget(view3d_group)

        for page in (general, weather_tab, online, agent_tab, view3d_tab):
            page.addStretch()

        # --- Buttons ---
        btn_layout = QHBoxLayout()
        btn_layout.addStretch()

        cancel_btn = QPushButton(self.tr("Cancel"))
        bind_signal(
            cancel_btn.clicked,
            self.reject,
            view_only="Closes Preferences without saving.",
        )
        btn_layout.addWidget(cancel_btn)

        save_btn = QPushButton(self.tr("Save"))
        save_btn.setDefault(True)
        # The adjustable settings go through set_app_setting; the keys and the Agent
        # API switches, never offered to an agent, are written directly (group D).
        bind_signal(save_btn.clicked, self._save_and_accept, op="set_app_setting")
        btn_layout.addWidget(save_btn)

        outer_layout.addLayout(btn_layout)
        self._button_row = btn_layout

    def _resize_to_content(self) -> None:
        """Open wide enough for all tabs and tall enough for the tallest tab,
        capped to the available screen.

        A scroll area alone would open at its small size hint on every monitor,
        forcing a scroll even where the form fits, and a fixed 600 px width clips
        the tab bar behind scroll arrows (#569, #986). Size from the tab bar
        and content instead, leaving room for the window frame and taskbar.
        """
        pages: list[QWidget] = []
        for index in range(self._tabs.count()):
            scroll = self._tabs.widget(index)
            if isinstance(scroll, QScrollArea):
                content = scroll.widget()
                if content is not None:
                    pages.append(content)
        for page in pages:
            page.adjustSize()
        self._tabs.ensurePolished()
        content_height = max((page.sizeHint().height() for page in pages), default=0)
        outer = self.layout()
        margins = outer.contentsMargins() if outer is not None else None
        spacing = outer.spacing() if outer is not None else 0
        tab_bar = self._tabs.tabBar()
        if tab_bar is not None:
            tab_bar.ensurePolished()
        tab_height = tab_bar.sizeHint().height() if tab_bar is not None else 0
        tab_width = tab_bar.sizeHint().width() if tab_bar is not None else 0
        h_margins = (margins.left() + margins.right()) if margins is not None else 0
        wanted_width = max(self.minimumWidth(), tab_width + h_margins + 24)
        wanted_height = (
            content_height
            + tab_height
            + self._button_row.sizeHint().height()
            + spacing
            + 2
            + ((margins.top() + margins.bottom()) if margins is not None else 0)
        )
        parent = self.parentWidget()
        screen = (
            (parent.screen() if parent is not None else None)
            or self.screen()
            or QApplication.primaryScreen()
        )
        if screen is not None:
            avail = screen.availableGeometry()
            wanted_width = min(wanted_width, max(self.minimumWidth(), avail.width() - 40))
            wanted_height = min(wanted_height, max(self.minimumHeight(), avail.height() - 40))
        self.resize(wanted_width, max(self.minimumHeight(), wanted_height))

    def _quantity_combos(self) -> tuple[tuple[str, QComboBox], ...]:
        return (
            ("length", self._unit_system_combo),
            ("area", self._unit_area_combo),
            ("volume", self._unit_volume_combo),
            ("temperature", self._unit_temperature_combo),
            ("precipitation", self._unit_precipitation_combo),
            ("mass", self._unit_mass_combo),
        )

    def _profile_from_combos(self) -> UnitProfile:
        return UnitProfile(
            length=UnitSystem(str(self._unit_system_combo.currentData())),
            area=UnitSystem(str(self._unit_area_combo.currentData())),
            volume=UnitSystem(str(self._unit_volume_combo.currentData())),
            temperature=UnitSystem(str(self._unit_temperature_combo.currentData())),
            precipitation=UnitSystem(str(self._unit_precipitation_combo.currentData())),
            mass=UnitSystem(str(self._unit_mass_combo.currentData())),
        )

    def _set_unit_profile(self, profile: UnitProfile) -> None:
        preset = profile.preset
        with QSignalBlocker(self._unit_preset_combo):
            self._unit_preset_combo.setCurrentIndex(
                self._unit_preset_combo.findData(preset.value)
            )
        for index, (quantity, combo) in enumerate(self._quantity_combos()):
            with QSignalBlocker(combo):
                combo.setCurrentIndex(
                    combo.findData(profile.system_for(quantity).value)
                )
            # The length combo is the legacy API's one field; leave it first.
            if index == 0:
                combo.setToolTip(self.tr("The system used for lengths and the canvas."))

    def _on_unit_preset_changed(self) -> None:
        preset = UnitPreset(str(self._unit_preset_combo.currentData()))
        if preset != UnitPreset.CUSTOM:
            self._set_unit_profile(UnitProfile.for_preset(preset))

    def _on_unit_quantity_changed(self) -> None:
        profile = self._profile_from_combos()
        preset = profile.preset
        with QSignalBlocker(self._unit_preset_combo):
            self._unit_preset_combo.setCurrentIndex(
                self._unit_preset_combo.findData(preset.value)
            )

    def _load_settings(self) -> None:
        from open_garden_planner.app.settings import get_settings

        settings = get_settings()
        self._set_unit_profile(settings.unit_profile)
        self._trefle_token.setText(settings.trefle_api_token)
        self._perenual_key.setText(settings.perenual_api_key)
        self._permapeople_key_id.setText(settings.permapeople_key_id)
        self._permapeople_key_secret.setText(settings.permapeople_key_secret)
        google_maps_key = settings.google_maps_api_key
        self._google_maps_key.setText(google_maps_key)
        self._geocoding_check.setChecked(settings.geocoding_enabled)
        if not google_maps_key and os.environ.get("OGP_GOOGLE_MAPS_KEY", "").strip():
            self._google_maps_key.setPlaceholderText(
                self.tr("Using OGP_GOOGLE_MAPS_KEY from environment")
            )
        self._frost_orange_spin.setValue(settings.frost_warning_orange_c)
        self._frost_red_spin.setValue(settings.frost_warning_red_c)
        self._notify_overdue_check.setChecked(settings.notify_overdue_tasks_on_startup)
        self._touch_gestures_check.setChecked(settings.touch_gestures_enabled)
        self._agent_api_check.setChecked(settings.agent_api_enabled)
        self._agent_api_port_spin.setValue(settings.agent_api_port)
        self._agent_api_writes_check.setChecked(settings.agent_api_writes_enabled)
        self._update_agent_api_url()
        self._refresh_agent_api_token_field()
        self._on_agent_api_toggled(settings.agent_api_enabled)
        index = self._view3d_quality_combo.findData(settings.view3d_quality)
        self._view3d_quality_combo.setCurrentIndex(max(index, 0))
        self._view3d_reduced_motion_check.setChecked(settings.view3d_reduced_motion)
        index = self._view3d_sky_combo.findData(settings.view3d_sky_model)
        self._view3d_sky_combo.setCurrentIndex(max(index, 0))

    def _on_agent_api_toggled(self, enabled: bool) -> None:
        """Enable/disable the port + URL rows alongside the Agent API checkbox."""
        self._agent_api_port_spin.setEnabled(enabled)
        self._agent_api_url_label.setEnabled(enabled)
        self._agent_api_connect_btn.setEnabled(enabled)
        self._agent_api_writes_check.setEnabled(enabled)
        # Token controls follow both toggles: API on AND writes on.
        self._on_agent_api_writes_toggled(
            enabled and self._agent_api_writes_check.isChecked()
        )

    def _on_agent_api_writes_toggled(self, enabled: bool) -> None:
        """Enable the token row only when both API and writes are on; refresh it."""
        active = enabled and self._agent_api_check.isChecked()
        self._agent_api_token_edit.setEnabled(active)
        self._agent_api_token_copy_btn.setEnabled(active)
        self._agent_api_token_regen_btn.setEnabled(active)
        self._refresh_agent_api_token_field()

    def _refresh_agent_api_token_field(self) -> None:
        """Show the token when writes are enabled, else a placeholder.

        Reading ``settings.agent_api_token`` auto-generates and persists a token
        on first access, so only touch it when writes are actually on — a user
        who never enables editing never gets a token written to settings.

        The field always shows the *settings* value (so clicking Regenerate is
        visibly effective) — but Regenerate persists immediately while the
        running server keeps validating whatever it was started with until a
        restart (which Save triggers). Rather than have Copy silently hand out
        a different value than what's displayed, the mismatch is surfaced as an
        explicit note instead.
        """
        from open_garden_planner.app.settings import get_settings

        if self._agent_api_check.isChecked() and self._agent_api_writes_check.isChecked():
            settings_token = get_settings().agent_api_token
            self._agent_api_token_edit.setText(settings_token)
            running_token = getattr(self.parent(), "agent_api_write_token", lambda: None)()
            self._agent_api_token_pending_note.setVisible(
                running_token is not None and running_token != settings_token
            )
        else:
            self._agent_api_token_edit.clear()
            self._agent_api_token_edit.setPlaceholderText(
                self.tr("Enable AI editing to generate a token")
            )
            self._agent_api_token_pending_note.setVisible(False)

    def _on_copy_agent_api_token(self) -> None:
        from PyQt6.QtWidgets import QApplication

        token = self._agent_api_token_edit.text()
        clipboard = QApplication.clipboard()
        if token and clipboard is not None:
            clipboard.setText(token)

    def _on_regenerate_agent_api_token(self) -> None:
        """Replace the token immediately (a deliberate revoke). Takes effect on
        the next server restart, which Save triggers via the change check."""
        from open_garden_planner.app.settings import get_settings

        get_settings().regenerate_agent_api_token()
        self._refresh_agent_api_token_field()

    def _update_agent_api_url(self) -> None:
        """Refresh the displayed connect URL when the port changes."""
        port = self._agent_api_port_spin.value()
        self._agent_api_url_label.setText(f"http://127.0.0.1:{port}/mcp")

    def _on_connect_ai_assistant(self) -> None:
        """Open the Connect AI Assistant dialog (US-D1.6) for the running server.

        Registering a client writes a persistent entry into that client's own
        config — unlike the "Server URL:" label, which merely displays a
        preview, this has a real external effect. So the URL must come from
        asking whether the server is actually running (the app's parent
        window owns that), never reconstructed from settings/widget state —
        a saved-and-applied port can still not be live (e.g. `PortInUseError`
        at startup), and that must never be silently registered as if it
        worked. ``ConnectAiAssistantDialog`` already shows a clear "disabled"
        view for ``None``.
        """
        from open_garden_planner.ui.dialogs.connect_ai_assistant_dialog import (
            ConnectAiAssistantDialog,
        )

        parent = self.parent()
        running_url = getattr(parent, "agent_api_running_url", lambda: None)()
        token = getattr(parent, "agent_api_write_token", lambda: None)()
        dialog = ConnectAiAssistantDialog(
            running_url,
            self,
            token=token,
            enabled_in_settings=self._agent_api_check.isChecked(),
        )
        dialog.exec()

    def _save_unit_profile(self, profile: UnitProfile) -> None:
        """Store the unit choice through ``set_app_setting``, the operation an agent's tool
        runs (#826): a preset as ``unit_preset``, a mix as each changed ``unit_*`` (each
        call applies the profile; the extra applies of a mix are accepted, so the GUI has no
        write path of its own)."""
        from open_garden_planner.app.settings import get_settings
        from open_garden_planner.core.operations import OperationRefused
        from open_garden_planner.core.unit_preference import Quantity
        from open_garden_planner.ui.operations.context import (
            app_operation_context,
            required_context,
        )
        from open_garden_planner.ui.operations.settings import set_app_setting

        current = get_settings().unit_profile
        if profile == current:
            return
        context = required_context(
            self._operation_context or app_operation_context(self), "PreferencesDialog")
        if context is None:
            return
        if profile.preset != UnitPreset.CUSTOM:
            changes = [("unit_preset", profile.preset.value)]
        else:
            changes = [
                (f"unit_{quantity.value}", profile.system_for(quantity).value)
                for quantity in Quantity
                if profile.system_for(quantity) != current.system_for(quantity)
            ]
        for key, value in changes:
            try:
                set_app_setting(context, key=key, value=value)
            except OperationRefused as refused:
                # The combos offer only valid systems; a refusal is logged, never shown.
                logger.warning("Unit setting %s refused: %s", key, refused.code)

    def _save_adjustable_settings(self, changes: list[tuple[str, Any]]) -> None:
        """Store each changed setting through ``set_app_setting``, the operation the
        agent's tool runs (#826 group B); an unchanged value is skipped. The fields
        offer only values inside each setting's limits, so a refusal is logged."""
        from open_garden_planner.core.operations import OperationRefused
        from open_garden_planner.ui.operations.context import (
            app_operation_context,
            required_context,
        )
        from open_garden_planner.ui.operations.settings import set_app_setting

        context = required_context(
            self._operation_context or app_operation_context(self), "PreferencesDialog")
        if context is None:
            return
        for key, value in changes:
            try:
                set_app_setting(context, key=key, value=value)
            except OperationRefused as refused:
                if refused.code != "unchanged":
                    logger.warning("Setting %s refused: %s", key, refused.code)

    def _save_address_lookup(self, allowed: bool) -> None:
        """Store the address-lookup consent through its GUI-only operation (#1041).

        ``set_address_lookup_allowed`` has no Agent API tool by design (parity exemption,
        category ``security``); an unchanged value is skipped.
        """
        from open_garden_planner.core.operations import OperationRefused
        from open_garden_planner.ui.operations.context import (
            app_operation_context,
            required_context,
        )
        from open_garden_planner.ui.operations.settings import set_address_lookup_allowed

        context = required_context(
            self._operation_context or app_operation_context(self), "PreferencesDialog")
        if context is None:
            return
        try:
            set_address_lookup_allowed(context, allowed=allowed)
        except OperationRefused as refused:
            if refused.code != "unchanged":
                logger.warning("Address lookup setting refused: %s", refused.code)

    def show_assistant(self) -> None:
        self._tabs.setCurrentIndex(self._assistant_index)

    def _save_and_accept(self) -> None:
        from open_garden_planner.app.settings import get_settings

        if not self.assistant.save(self._operation_context):
            self.show_assistant()
            return

        # Commit and capture spinbox edits BEFORE applying the new unit profile:
        # switching temperature units triggers TemperatureSpinBox._on_units_changed()
        # which resets the text to the last committed value under QSignalBlocker,
        # discarding any uncommitted keystrokes in Imperial mode (#907).
        self._frost_orange_spin.interpretText()
        self._frost_red_spin.interpretText()
        frost_orange_c = self._frost_orange_spin.value()
        frost_red_c = self._frost_red_spin.value()

        settings = get_settings()
        self._save_unit_profile(self._profile_from_combos())
        # Apply now, so a surface that is open behind the dialog follows the
        # choice at once; the main window applies it again after exec().
        from open_garden_planner.core.unit_preference import get_unit_preference

        get_unit_preference().set_profile(settings.unit_profile)
        settings.trefle_api_token = self._trefle_token.text().strip()
        settings.perenual_api_key = self._perenual_key.text().strip()
        settings.permapeople_key_id = self._permapeople_key_id.text().strip()
        settings.permapeople_key_secret = self._permapeople_key_secret.text().strip()
        settings.google_maps_api_key = self._google_maps_key.text().strip()
        self._save_address_lookup(self._geocoding_check.isChecked())
        # The keys and the Agent API's own switches are never offered to an agent
        # (section 8.19): written here, and only here.
        settings.agent_api_enabled = self._agent_api_check.isChecked()
        settings.agent_api_port = self._agent_api_port_spin.value()
        settings.agent_api_writes_enabled = self._agent_api_writes_check.isChecked()
        self._save_adjustable_settings([
            ("frost_warning_orange_c", frost_orange_c),
            ("frost_warning_red_c", frost_red_c),
            ("notify_overdue_tasks_on_startup", self._notify_overdue_check.isChecked()),
            ("touch_gestures_enabled", self._touch_gestures_check.isChecked()),
            ("view3d_quality", str(self._view3d_quality_combo.currentData())),
            ("view3d_reduced_motion", self._view3d_reduced_motion_check.isChecked()),
            ("view3d_sky_model", str(self._view3d_sky_combo.currentData())),
        ])
        settings.sync()
        self.accept()

    def _test_api(self, api_name: str) -> None:
        """Test connectivity for the given API using current field values."""
        from open_garden_planner.services.plant_api.perenual_client import PerenualClient
        from open_garden_planner.services.plant_api.permapeople_client import PermapeopleClient
        from open_garden_planner.services.plant_api.trefle_client import TrefleClient

        try:
            if api_name == "trefle":
                token = self._trefle_token.text().strip()
                if not token:
                    QMessageBox.warning(
                        self, self.tr("Test"), self.tr("Please enter a Trefle API token first.")
                    )
                    return
                client = TrefleClient(api_token=token)
            elif api_name == "perenual":
                key = self._perenual_key.text().strip()
                if not key:
                    QMessageBox.warning(
                        self, self.tr("Test"), self.tr("Please enter a Perenual API key first.")
                    )
                    return
                client = PerenualClient(api_key=key)
            elif api_name == "permapeople":
                key_id = self._permapeople_key_id.text().strip()
                key_secret = self._permapeople_key_secret.text().strip()
                if not key_id or not key_secret:
                    QMessageBox.warning(
                        self,
                        self.tr("Test"),
                        self.tr("Please enter both Permapeople Key ID and Key Secret."),
                    )
                    return
                client = PermapeopleClient(key_id=key_id, key_secret=key_secret)
            else:
                return

            if self._api_test_future is not None:
                self._finish_api_test()  # a second click replaces the first call
            future: Future[bool] = Future()
            self._api_test_future = future
            self._api_test_client_name = client.name

            def work() -> None:
                try:
                    result = client.is_available()
                except BaseException as exc:  # surfaced on the main thread by the poll
                    with contextlib.suppress(InvalidStateError):
                        future.set_exception(exc)
                else:
                    with contextlib.suppress(InvalidStateError):
                        future.set_result(result)

            self.setCursor(Qt.CursorShape.WaitCursor)
            threading.Thread(target=work, name="api-test", daemon=True).start()
            self._api_test_timer.start()
        except Exception as e:
            self.unsetCursor()
            logger.warning(f"API test failed for {api_name}: {e}")
            QMessageBox.critical(
                self,
                self.tr("Test Error"),
                self.tr("Error testing {api}: {error}").format(
                    api=api_name.capitalize(), error=str(e)
                ),
            )

    def _poll_api_test(self) -> None:
        """Show the result of the background API test once it has finished."""
        future = self._api_test_future
        if future is None or not future.done():
            return
        self._api_test_timer.stop()
        self._api_test_future = None
        self.unsetCursor()
        try:
            available = future.result()
        except Exception as error:  # the network call failed
            logger.warning(f"API test failed: {error}")
            QMessageBox.critical(
                self,
                self.tr("Test Error"),
                self.tr("Error testing {api}: {error}").format(
                    api=self._api_test_client_name, error=str(error)
                ),
            )
            return
        if available:
            QMessageBox.information(
                self,
                self.tr("Test Successful"),
                self.tr("Connection to {api} is working.").format(
                    api=self._api_test_client_name
                ),
            )
        else:
            QMessageBox.warning(
                self,
                self.tr("Test Failed"),
                self.tr(
                    "Could not connect to {api}. Please check your credentials."
                ).format(api=self._api_test_client_name),
            )

    def _finish_api_test(self) -> None:
        """Stop polling and cancel the call when the dialog is accepted, rejected or closed."""
        self._api_test_timer.stop()
        future = self._api_test_future
        self._api_test_future = None
        self.unsetCursor()
        if future is not None and not future.done():
            future.cancel()

    def closeEvent(self, event: Any) -> None:
        """Stop polling; a running network call cannot touch the closed dialog."""
        self._finish_api_test()
        super().closeEvent(event)
