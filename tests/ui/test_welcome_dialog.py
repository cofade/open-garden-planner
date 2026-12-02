"""Tests for the Welcome dialog."""

import pytest
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QCheckBox, QListWidget, QPushButton

from open_garden_planner.app.settings import get_settings
from open_garden_planner.ui.dialogs import WelcomeDialog


def _bare_context() -> object:
    """A context over no window: Save stores the settings through ``set_app_setting``,
    which a dialog without the app's context drops (#826 group B1)."""
    from types import SimpleNamespace

    from open_garden_planner.ui.operations.context import OpContext

    return OpContext(SimpleNamespace())


class TestWelcomeDialog:
    """Tests for WelcomeDialog."""

    @pytest.fixture(autouse=True)
    def setup(self, qtbot):
        """Set up test fixtures."""
        # Clear recent files before each test
        get_settings().clear_recent_files()

    def test_dialog_creation(self, qtbot):
        """Test that dialog can be created."""
        dialog = WelcomeDialog()
        assert dialog is not None

    def test_dialog_title(self, qtbot):
        """Test dialog has correct title."""
        dialog = WelcomeDialog()
        assert "Welcome" in dialog.windowTitle()

    def test_dialog_is_modal(self, qtbot):
        """Test dialog is modal."""
        dialog = WelcomeDialog()
        assert dialog.isModal()

    def test_dialog_has_new_project_button(self, qtbot):
        """Test dialog has New Project button."""
        dialog = WelcomeDialog()
        buttons = dialog.findChildren(QPushButton)
        button_texts = [b.text() for b in buttons]
        assert "New Project" in button_texts

    def test_dialog_has_open_project_button(self, qtbot):
        """Test dialog has Open Project button."""
        dialog = WelcomeDialog()
        buttons = dialog.findChildren(QPushButton)
        button_texts = [b.text() for b in buttons]
        assert "Open Project..." in button_texts

    def test_dialog_has_recent_list(self, qtbot):
        """Test dialog has recent projects list."""
        dialog = WelcomeDialog()
        list_widget = dialog.findChild(QListWidget, "recent_projects_list")
        assert list_widget is not None

    def test_dialog_has_checkbox(self, qtbot):
        """Test dialog has 'show on startup' checkbox."""
        dialog = WelcomeDialog()
        checkbox = dialog.findChild(QCheckBox)
        assert checkbox is not None
        assert "startup" in checkbox.text().lower()

    def test_new_project_signal(self, qtbot):
        """Test new project signal is emitted."""
        dialog = WelcomeDialog()
        buttons = dialog.findChildren(QPushButton)
        new_button = next(b for b in buttons if b.text() == "New Project")

        with qtbot.waitSignal(dialog.new_project_requested):
            new_button.click()

    def test_open_project_signal(self, qtbot):
        """Test open project signal is emitted."""
        dialog = WelcomeDialog()
        buttons = dialog.findChildren(QPushButton)
        open_button = next(b for b in buttons if b.text() == "Open Project...")

        with qtbot.waitSignal(dialog.open_project_requested):
            open_button.click()

    def test_checkbox_updates_settings(self, qtbot):
        """Test checkbox updates settings."""
        # The suite's autouse conftest guard pre-sets the flag False, so start
        # from True — otherwise setChecked(False) emits nothing and the assert
        # below would only re-read the fixture's value.
        get_settings().show_welcome_on_startup = True
        dialog = WelcomeDialog(operation_context=_bare_context())
        checkbox = dialog.findChild(QCheckBox)
        assert checkbox.isChecked()

        # Uncheck the checkbox
        checkbox.setChecked(False)
        assert not get_settings().show_welcome_on_startup

        # Check the checkbox
        checkbox.setChecked(True)
        assert get_settings().show_welcome_on_startup

    def test_empty_recent_shows_placeholder(self, qtbot):
        """Test empty recent list shows placeholder."""
        dialog = WelcomeDialog()
        list_widget = dialog.findChild(QListWidget, "recent_projects_list")

        assert list_widget.count() == 1
        item = list_widget.item(0)
        assert "No recent" in item.text()
        # Placeholder should not be selectable
        assert not (item.flags() & Qt.ItemFlag.ItemIsSelectable)

    def test_clear_recent_button(self, qtbot):
        """Test clear recent button exists."""
        dialog = WelcomeDialog()
        buttons = dialog.findChildren(QPushButton)
        button_texts = [b.text() for b in buttons]
        assert "Clear Recent" in button_texts

    def test_minimum_size(self, qtbot):
        """Test dialog has minimum size."""
        dialog = WelcomeDialog()
        assert dialog.minimumWidth() >= 400
        assert dialog.minimumHeight() >= 300
