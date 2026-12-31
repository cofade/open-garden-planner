"""The chat surface uses native, selectable widgets and no network."""

from __future__ import annotations

import pytest
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QFrame, QLabel, QPushButton

from open_garden_planner.app.application import GardenPlannerApp
from open_garden_planner.assistant.events import (
    RunFailedEvent,
    TextDeltaEvent,
    ToolCallFinishedEvent,
    ToolCallStartedEvent,
)
from open_garden_planner.config.settings import get_settings
from open_garden_planner.ui.assistant.cards import Message, ToolCard
from open_garden_planner.ui.dialogs.shortcuts_dialog import ShortcutsDialog


@pytest.fixture
def window(qtbot):
    settings = get_settings()
    settings.show_welcome_on_startup = False
    settings.assistant_provider = "openai-compatible"
    settings.assistant_model = "local-model"
    settings.assistant_base_url = "http://localhost:1234/v1"
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    win.show()
    yield win
    win.close()


def test_short_question_does_not_absorb_spare_height(window, qtbot, monkeypatch):
    window._assistant_action.trigger()
    dock = window.assistant_dock
    monkeypatch.setattr(dock.host, "send", lambda _: True)
    dock.composer.setPlainText("Beds?")
    dock.send_button.click()
    qtbot.wait(50)
    question = dock.findChild(Message, "question")
    assert question.height() <= question.sizeHint().height() + 2


def test_tool_details_fit_their_contents(window, qtbot, monkeypatch):
    window._assistant_action.trigger()
    dock = window.assistant_dock
    window.resize(1300, 960)
    monkeypatch.setattr(dock.host, "send", lambda _: True)
    dock.composer.setPlainText("Beds?")
    dock.send_button.click()
    dock.host.event_received.emit(ToolCallStartedEvent("a", "list_objects", {}, "read"))
    card = dock.findChild(ToolCard)
    card.details.click()
    qtbot.wait(50)
    assert card.height() <= card.sizeHint().height() + 2


def test_view_action_keyboard_and_close(window, qtbot):
    dock = window.assistant_dock
    assert not dock.isVisible()
    assert window.dockWidgetArea(dock) == Qt.DockWidgetArea.RightDockWidgetArea
    action = window._assistant_action
    assert action in window._view_menu.actions()
    assert action.shortcut().toString() == "Ctrl+Shift+A"
    shortcuts = ShortcutsDialog()
    qtbot.addWidget(shortcuts)
    labels = [label.text() for label in shortcuts.findChildren(QLabel)]
    shortcut = shortcuts._localize_shortcut(action.shortcut().toString())
    assert labels[labels.index(shortcut) + 1] == action.text()
    action.trigger()
    assert dock.isVisible() and action.isChecked()
    action.trigger()
    assert not dock.isVisible()
    window.activateWindow()
    qtbot.waitUntil(window.isActiveWindow)
    qtbot.keyClick(window, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier)
    assert dock.isVisible()
    dock.close()
    assert not action.isChecked()


def test_turn_controls_and_tool_status(window, qtbot, monkeypatch):
    window._assistant_action.trigger()
    dock = window.assistant_dock
    questions = []
    monkeypatch.setattr(dock.host, "send", lambda text: questions.append(text) or True)
    dock.composer.setPlainText("Count")
    dock.composer.moveCursor(dock.composer.textCursor().MoveOperation.End)
    qtbot.keyClick(dock.composer, Qt.Key.Key_Return, Qt.KeyboardModifier.ShiftModifier)
    qtbot.keyClicks(dock.composer, "beds")
    assert not questions
    qtbot.keyClick(dock.composer, Qt.Key.Key_Return)
    assert questions == ["Count\nbeds"]
    assert dock.findChild(Message, "question").raw == questions[0]
    assert dock.stop_button.isVisible() and dock.progress.isVisible()
    emit = dock.host.event_received.emit
    emit(TextDeltaEvent("Looking"))
    emit(TextDeltaEvent(" now"))
    qtbot.waitUntil(lambda: dock.findChild(Message, "answer").body.toPlainText() == "Looking now")
    emit(ToolCallStartedEvent("a", "list_objects", {"limit": 1}, "read"))
    card = dock.findChild(ToolCard)
    assert card._spinner.isActive() and card.data.isHidden()
    card.details.click()
    emit(ToolCallFinishedEvent("a", "list_objects", True, "", {"count": 3}))
    assert not card._spinner.isActive()
    assert card.state.accessibleName() == card.tr("Completed")
    assert not card.state.pixmap().isNull() and card.badge.text() == card.tr("Read")
    light_icon = card.state.pixmap().cacheKey()
    card.apply_theme_colors({"text_primary": "#123456"})
    assert card.state.pixmap().cacheKey() != light_icon
    assert '"count": 3' in card.data.toPlainText() and '"limit": 1' in card.data.toPlainText()
    emit(ToolCallStartedEvent("b", "get_object", {}, "read"))
    emit(ToolCallFinishedEvent("b", "get_object", False, "", error="No such item"))
    assert dock.findChild(QLabel, "failure").text() == "No such item"
    emit(RunFailedEvent("sensitive provider detail", True))
    dock.host.state_changed.emit("idle")
    error = dock.findChild(QFrame, "error")
    assert "sensitive" not in error.findChild(QLabel).text()
    assert dock.send_button.isVisible()
    next(b for b in error.findChildren(QPushButton) if b.text() == dock.tr("Retry")).click()
    assert questions == ["Count\nbeds"] * 2


def test_scroll_and_long_content(window, qtbot, monkeypatch):
    window._assistant_action.trigger()
    dock = window.assistant_dock
    monkeypatch.setattr(dock.host, "send", lambda _: True)
    dock.suggestions[0][0].click()
    emit = dock.host.event_received.emit
    emit(TextDeltaEvent("A long paragraph about tomatoes. " * 120))
    qtbot.waitUntil(lambda: dock.bar.maximum() > 0)
    assert dock.bar.value() == dock.bar.maximum()
    dock.bar.setValue(0)
    before = dock.bar.maximum()
    emit(TextDeltaEvent("More words " * 100))
    qtbot.waitUntil(lambda: dock.bar.maximum() > before)
    assert dock.bar.value() == 0
    dock.host.state_changed.emit("idle")
    answer = dock.findChild(Message, "answer")
    assert answer.more.isVisible()
    short = answer.body.height()
    answer.more.click()
    assert answer.body.height() > short
