"""Masked provider controls, local presets and asynchronous feedback."""

import threading
from unittest.mock import Mock

import pytest
from PyQt6.QtCore import QCoreApplication, QTranslator
from PyQt6.QtWidgets import QLineEdit, QPushButton

from open_garden_planner.config import assistant_keys
from open_garden_planner.config.settings import get_settings
from open_garden_planner.ui.assistant import preferences
from open_garden_planner.ui.assistant.preferences import AssistantPreferences
from open_garden_planner.ui.assistant.setup import saved_config


@pytest.fixture
def page(qtbot, monkeypatch):
    monkeypatch.delenv("OGP_ASSISTANT_OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("OGP_ASSISTANT_OPENAI_COMPATIBLE_API_KEY", raising=False)
    widget = AssistantPreferences()
    qtbot.addWidget(widget)
    widget.show()
    return widget


def test_locked_vault_allows_keyless_models_and_disables_cloud_test(page, monkeypatch):
    vault = Mock()
    vault.get_password.side_effect = RuntimeError("locked")
    monkeypatch.setattr(assistant_keys, "_backend", lambda: vault)
    page._preset("ollama")
    assert page.test_button.isEnabled() and page.save(None)
    page.model.setText("another-model")
    assert page.save(None)
    assert saved_config().model == "another-model"
    vault.get_password.assert_not_called()
    page.provider.setCurrentIndex(page.provider.findData("openai"))
    assert not page.test_button.isEnabled() and not page.save(None)
    page._preset("lm_studio")
    assert page.test_button.isEnabled() and page.save(None)


def test_mask_reveal_switch_clear_and_validation(page):
    page.provider.setCurrentIndex(page.provider.findData("openai"))
    page.model.setText("test model")
    page.key.setText("demo-secret")
    assert page.key.echoMode() == QLineEdit.EchoMode.Password
    assert "plain text" in page.note.text()
    assert not page.save(None) and not get_settings().assistant_provider
    page.model.setText("test-model")
    assert page.save(None)
    page.show_key.click()
    assert page.key.echoMode() == QLineEdit.EchoMode.Normal
    page.provider.setCurrentIndex(page.provider.findData("google"))
    assert not page.key.text() and page.key.echoMode() == QLineEdit.EchoMode.Password
    page.provider.setCurrentIndex(page.provider.findData("openai"))
    assert page.key.text() == "demo-secret"
    page.clear_key.click()
    assert saved_config() is not None
    assert page.save(None) and saved_config() is None
    assert not get_settings().assistant_onboarded


@pytest.mark.parametrize(("preset", "port"), [("ollama", 11434), ("lm_studio", 1234)])
def test_presets(page, preset, port):
    page.findChild(QPushButton, preset).click()
    assert page.provider.currentData() == "openai-compatible"
    assert page.url.text() == f"http://localhost:{port}/v1"
    assert page.model.text() and not page.model.isReadOnly()
    page.key.setText("do-not-forward")
    page.url.setText("https://different.test")
    assert not page.key.text()


@pytest.mark.parametrize("success", [True, False])
def test_connection_feedback_is_translated_and_background(page, qtbot, monkeypatch, success):
    class Translator(QTranslator):
        def translate(self, context, sourceText, disambiguation=None, n=-1):
            return "translated " + sourceText if context == "AssistantPreferences" else ""

    seen = []

    async def fake(config):
        seen.append((config, threading.current_thread()))
        return success

    monkeypatch.setattr(preferences, "check_connection", fake)
    page._preset("ollama")
    translator = Translator()
    QCoreApplication.installTranslator(translator)
    try:
        page.test_button.click()
        qtbot.waitUntil(page.test_button.isEnabled)
        assert seen[0][1] is not threading.main_thread()
        assert seen[0][0].model == page.model.text()
        assert page.status.text().startswith("translated " + ("Connected" if success else "Connection failed"))
        assert not get_settings().assistant_provider
    finally:
        QCoreApplication.removeTranslator(translator)


def test_environment_override_never_populates_the_field(page, monkeypatch):
    monkeypatch.setenv("OGP_ASSISTANT_OPENAI_API_KEY", "from-env")
    page.provider.setCurrentIndex(page.provider.findData("openai"))
    assert not page.key.isEnabled() and not page.key.text()
    assert "environment" in page.note.text()
    page.model.setText("test-model")
    assert page.save(None)
    assert not get_settings()._settings.contains("assistant/keys/openai")
