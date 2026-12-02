"""Welcome dialog shown at application startup."""

from pathlib import Path

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QFont, QPixmap
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from open_garden_planner.app.settings import get_settings
from open_garden_planner.ui.operations.binding import bind_signal
from open_garden_planner.ui.theme import theme_qcolor


class WelcomeDialog(QDialog):
    """Welcome screen shown at application startup.

    Displays the application logo, recent projects list, and quick actions
    for creating a new project or opening an existing one.

    Signals:
        new_project_requested: Emitted when user clicks "New Project"
        open_project_requested: Emitted when user clicks "Open Project"
        recent_project_selected: Emitted with file path when user selects a recent project
    """

    new_project_requested = pyqtSignal()
    open_project_requested = pyqtSignal()
    recent_project_selected = pyqtSignal(str)
    template_selected = pyqtSignal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        """Initialize the Welcome dialog."""
        super().__init__(parent)

        self.setWindowTitle(self.tr("Welcome to Open Garden Planner"))
        self.setModal(True)
        app = QApplication.instance()
        if isinstance(app, QApplication) and not app.windowIcon().isNull():
            self.setWindowIcon(app.windowIcon())
        self.setMinimumSize(600, 500)
        self.setMaximumSize(800, 700)

        self._selected_file: str | None = None
        self._setup_ui()

    def _setup_ui(self) -> None:
        """Set up the dialog UI."""
        layout = QVBoxLayout(self)
        layout.setSpacing(20)
        layout.setContentsMargins(30, 30, 30, 30)

        # Banner/Logo at top
        self._setup_banner(layout)

        # Main content area with recent projects and actions
        content_layout = QHBoxLayout()
        content_layout.setSpacing(30)

        # Left side: Recent Projects
        self._setup_recent_projects(content_layout)

        # Right side: Actions
        self._setup_actions(content_layout)

        from open_garden_planner.ui.widgets.template_gallery import TemplateGallery

        tabs = QTabWidget()
        recent_tab = QWidget()
        recent_tab.setLayout(content_layout)
        tabs.addTab(recent_tab, self.tr("Recent Projects"))
        self._gallery = TemplateGallery()
        self._gallery.template_selected.connect(self._on_template_selected)
        # A tab label reads "&" as a mnemonic marker and drops it ("Examples
        # templates", #792); doubled, it is the character. Escaped HERE so the
        # source string and its translations stay as they are.
        tabs.addTab(self._gallery, self.tr("Examples & templates").replace("&", "&&"))
        tabs.currentChanged.connect(lambda index: self._banner_label.setVisible(index == 0))
        layout.addWidget(tabs, stretch=1)

        # Bottom: Don't show again checkbox
        self._setup_footer(layout)

    def _setup_banner(self, layout: QVBoxLayout) -> None:
        """Set up the banner image at the top."""
        banner_label = QLabel()
        self._banner_label = banner_label
        banner_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        # Load banner image
        resources_dir = Path(__file__).parent.parent.parent / "resources" / "icons"
        banner_path = resources_dir / "banner.png"

        if banner_path.exists():
            pixmap = QPixmap(str(banner_path))
            # Scale to fit dialog width while maintaining aspect ratio
            scaled = pixmap.scaledToWidth(
                540, Qt.TransformationMode.SmoothTransformation
            )
            banner_label.setPixmap(scaled)
        else:
            # Fallback if banner not found
            banner_label.setText(self.tr("Open Garden Planner"))
            font = QFont()
            font.setPointSize(24)
            font.setBold(True)
            banner_label.setFont(font)

        layout.addWidget(banner_label)

    def _setup_recent_projects(self, layout: QHBoxLayout) -> None:
        """Set up the recent projects list."""
        recent_widget = QWidget()
        recent_layout = QVBoxLayout(recent_widget)
        recent_layout.setContentsMargins(0, 0, 0, 0)
        recent_layout.setSpacing(10)

        # Header
        header = QLabel(self.tr("Recent Projects"))
        header_font = QFont()
        header_font.setPointSize(12)
        header_font.setBold(True)
        header.setFont(header_font)
        recent_layout.addWidget(header)

        # List widget for recent files - use native styling
        self._recent_list = QListWidget()
        self._recent_list.setObjectName("recent_projects_list")
        self._recent_list.setAlternatingRowColors(True)
        self._recent_list.itemDoubleClicked.connect(self._on_recent_double_clicked)
        self._recent_list.itemSelectionChanged.connect(self._on_selection_changed)

        # Populate recent files
        self._populate_recent_files()

        recent_layout.addWidget(self._recent_list, stretch=1)

        # Clear recent button - use native styling
        clear_btn = QPushButton(self.tr("Clear Recent"))
        clear_btn.clicked.connect(self._on_clear_recent)
        recent_layout.addWidget(clear_btn)

        layout.addWidget(recent_widget, stretch=2)

    def _setup_actions(self, layout: QHBoxLayout) -> None:
        """Set up the action buttons."""
        actions_widget = QWidget()
        actions_layout = QVBoxLayout(actions_widget)
        actions_layout.setContentsMargins(0, 0, 0, 0)
        actions_layout.setSpacing(15)

        # Header
        header = QLabel(self.tr("Get Started"))
        header_font = QFont()
        header_font.setPointSize(12)
        header_font.setBold(True)
        header.setFont(header_font)
        actions_layout.addWidget(header)

        # CTA sizing only — all colors come from theme.py's
        # QPushButton[buttonRole="primary"/"secondary"] rules, so the buttons
        # follow the active light/dark theme automatically.
        cta_size_qss = "padding: 15px 20px; font-size: 14px;"

        # New Project button (primary)
        new_project_btn = QPushButton(self.tr("New Project"))
        new_project_btn.setProperty("buttonRole", "primary")
        new_project_btn.setStyleSheet(cta_size_qss)
        new_project_btn.clicked.connect(self._on_new_project)
        actions_layout.addWidget(new_project_btn)

        # Open Project button
        open_project_btn = QPushButton(self.tr("Open Project..."))
        open_project_btn.setProperty("buttonRole", "secondary")
        open_project_btn.setStyleSheet(cta_size_qss)
        open_project_btn.clicked.connect(self._on_open_project)
        actions_layout.addWidget(open_project_btn)

        # Open Selected button (for recent projects)
        self._open_selected_btn = QPushButton(self.tr("Open Selected"))
        self._open_selected_btn.setProperty("buttonRole", "secondary")
        self._open_selected_btn.setStyleSheet(cta_size_qss)
        self._open_selected_btn.setEnabled(False)
        self._open_selected_btn.clicked.connect(self._on_open_selected)
        actions_layout.addWidget(self._open_selected_btn)

        # Separator
        separator = QFrame()
        separator.setFrameShape(QFrame.Shape.HLine)
        separator.setFrameShadow(QFrame.Shadow.Sunken)
        actions_layout.addWidget(separator)

        # Tips section - use default text color
        tips_label = QLabel(
            self.tr("<b>Tip:</b> Double-click a recent project to open it directly.")
        )
        tips_label.setWordWrap(True)
        actions_layout.addWidget(tips_label)

        actions_layout.addStretch()

        layout.addWidget(actions_widget, stretch=1)

    def _setup_footer(self, layout: QVBoxLayout) -> None:
        """Set up the footer with the checkbox."""
        footer_layout = QHBoxLayout()

        self._show_on_startup_checkbox = QCheckBox(self.tr("Show this screen on startup"))
        self._show_on_startup_checkbox.setChecked(get_settings().show_welcome_on_startup)
        self._show_on_startup_checkbox.stateChanged.connect(self._on_checkbox_changed)

        footer_layout.addWidget(self._show_on_startup_checkbox)
        footer_layout.addStretch()

        # Close button - use native styling
        close_btn = QPushButton(self.tr("Close"))
        bind_signal(close_btn.clicked, self.reject, view_only="Closes the welcome window.")
        footer_layout.addWidget(close_btn)

        layout.addLayout(footer_layout)

    def _populate_recent_files(self) -> None:
        """Populate the recent files list."""
        self._recent_list.clear()
        recent_files = get_settings().recent_files

        if not recent_files:
            # Show placeholder
            placeholder = QListWidgetItem(self.tr("No recent projects"))
            placeholder.setFlags(Qt.ItemFlag.NoItemFlags)
            placeholder.setForeground(theme_qcolor("text_disabled"))
            self._recent_list.addItem(placeholder)
            return

        for file_path in recent_files:
            path = Path(file_path)
            if path.exists():
                item = QListWidgetItem()
                item.setText(path.stem)
                item.setToolTip(str(path))
                item.setData(Qt.ItemDataRole.UserRole, str(path))
                self._recent_list.addItem(item)
            else:
                # Show missing files with indicator
                item = QListWidgetItem()
                item.setText(self.tr("{name} (not found)").format(name=path.stem))
                item.setToolTip(self.tr("File not found: {path}").format(path=path))
                item.setData(Qt.ItemDataRole.UserRole, str(path))
                item.setForeground(theme_qcolor("text_disabled"))
                self._recent_list.addItem(item)

    def _on_selection_changed(self) -> None:
        """Handle selection change in recent list."""
        selected_items = self._recent_list.selectedItems()
        if selected_items:
            item = selected_items[0]
            file_path = item.data(Qt.ItemDataRole.UserRole)
            if file_path and Path(file_path).exists():
                self._selected_file = file_path
                self._open_selected_btn.setEnabled(True)
            else:
                self._selected_file = None
                self._open_selected_btn.setEnabled(False)
        else:
            self._selected_file = None
            self._open_selected_btn.setEnabled(False)

    def _on_recent_double_clicked(self, item: QListWidgetItem) -> None:
        """Handle double-click on a recent project."""
        file_path = item.data(Qt.ItemDataRole.UserRole)
        if file_path and Path(file_path).exists():
            self.recent_project_selected.emit(file_path)
            self.accept()

    def _on_new_project(self) -> None:
        """Handle New Project button click."""
        self.new_project_requested.emit()
        self.accept()

    def _on_template_selected(self, path: str) -> None:
        self.template_selected.emit(path)
        self.accept()

    def _on_open_project(self) -> None:
        """Handle Open Project button click."""
        self.open_project_requested.emit()
        self.accept()

    def _on_open_selected(self) -> None:
        """Handle Open Selected button click."""
        if self._selected_file:
            self.recent_project_selected.emit(self._selected_file)
            self.accept()

    def _on_clear_recent(self) -> None:
        """Handle Clear Recent button click."""
        get_settings().clear_recent_files()
        self._populate_recent_files()
        self._open_selected_btn.setEnabled(False)
        self._selected_file = None

    def _on_checkbox_changed(self, state: int) -> None:
        """Handle checkbox state change."""
        get_settings().show_welcome_on_startup = state == Qt.CheckState.Checked.value

    @property
    def selected_file(self) -> str | None:
        """Get the selected file path, if any."""
        return self._selected_file
