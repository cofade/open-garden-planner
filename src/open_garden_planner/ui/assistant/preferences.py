"""Preferences page. Only Save changes settings or the credential store."""

from __future__ import annotations

import asyncio
import threading
from concurrent.futures import Future
from typing import cast

from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import (
    QComboBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
)

from open_garden_planner.assistant.config import (
    LOCAL_PRESETS,
    PROVIDERS,
    AssistantConfig,
    ProviderKind,
)
from open_garden_planner.assistant.providers import check_connection
from open_garden_planner.config.assistant_keys import (
    AssistantKeys,
    CredentialError,
)
from open_garden_planner.config.settings import environment_key, get_settings
from open_garden_planner.ui.assistant.setup import configuration
from open_garden_planner.ui.operations.binding import bind_signal
from open_garden_planner.ui.operations.context import OpContext
from open_garden_planner.ui.operations.settings import configure_assistant


class AssistantPreferences(QGroupBox):
    def __init__(self) -> None:
        super().__init__()
        self.setTitle(self.tr("Garden Assistant"))
        self._keys: AssistantKeys | None = None
        self._test: Future[bool] | None = None
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._poll)
        self._dirty = False
        self._stale = False
        layout = QVBoxLayout(self)
        privacy = QLabel(self.tr(
            "Your messages and plan context go directly to the provider you choose. "
            "Open Garden Planner sends no telemetry and stores no key on its servers."
        ))
        privacy.setWordWrap(True)
        layout.addWidget(privacy)
        presets = QHBoxLayout()
        presets.addWidget(QLabel(self.tr("Local presets")))
        for name, title in (("ollama", self.tr("Ollama")), ("lm_studio", self.tr("LM Studio"))):
            button = QPushButton(title)
            button.setObjectName(name)
            bind_signal(button.clicked, lambda _, n=name: self._preset(n),
                        view_only="Fills the local model form.")
            presets.addWidget(button)
        presets.addStretch()
        layout.addLayout(presets)
        self.form = QFormLayout()
        layout.addLayout(self.form)
        self.provider = QComboBox()
        self.provider.addItem(self.tr("Choose a provider"), "")
        for code, label in zip(PROVIDERS, (
            self.tr("OpenAI"), self.tr("Anthropic"), self.tr("Google"), self.tr("OpenAI-compatible")
        ), strict=True):
            self.provider.addItem(label, code)
        self.form.addRow(self.tr("Provider"), self.provider)
        self.model = QLineEdit()
        self.model.setPlaceholderText(self.tr("Model ID from your provider"))
        self.form.addRow(self.tr("Model"), self.model)
        self.url = QLineEdit()
        self.form.addRow(self.tr("Base URL"), self.url)
        key_row = QHBoxLayout()
        self.key = QLineEdit()
        self.key.setEchoMode(QLineEdit.EchoMode.Password)
        key_row.addWidget(self.key)
        self.show_key = QPushButton(self.tr("Show"))
        self.show_key.setCheckable(True)
        self.clear_key = QPushButton(self.tr("Clear"))
        key_row.addWidget(self.show_key)
        key_row.addWidget(self.clear_key)
        self.form.addRow(self.tr("API key"), key_row)
        self.note = QLabel()
        self.note.setWordWrap(True)
        layout.addWidget(self.note)
        self.test_button = QPushButton(self.tr("Test connection"))
        layout.addWidget(self.test_button)
        self.status = QLabel()
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        store = get_settings()
        self.provider.setCurrentIndex(max(0, self.provider.findData(store.assistant_provider)))
        self.model.setText(store.assistant_model if self._provider() else "")
        self.url.setText(store.assistant_base_url)
        self._load_key()
        bind_signal(self.show_key.toggled, self._reveal, view_only="Shows or masks the key.")
        bind_signal(self.clear_key.clicked, self.key.clear, view_only="Clears the draft key field.")
        bind_signal(self.provider.currentIndexChanged, self._switch, view_only="Changes the provider form.")
        bind_signal(self.url.textChanged, self._endpoint_changed, view_only="Separates endpoint credentials.")
        for field in (self.model, self.url, self.key):
            bind_signal(field.textChanged, self._edited, view_only="Invalidates draft connection feedback.")
        bind_signal(self.test_button.clicked, self._start_test,
                    view_only="Tests the private provider settings without sending plan data.")

    def _provider(self) -> ProviderKind:
        return cast(ProviderKind, self.provider.currentData())

    def _edited(self) -> None:
        self._dirty = True
        self.status.clear()
        if self._test:
            self._stale = True

    def _switch(self) -> None:
        self._edited()
        store = get_settings()
        self.url.setText(store.assistant_base_url)
        use_saved = self._provider() and self._provider() == store.assistant_provider
        self.model.setText(store.assistant_model if use_saved else "")
        self._load_key()

    def _load_key(self) -> None:
        provider = self._provider()
        self.show_key.setChecked(False)
        self.key.setText("")
        self.form.setRowVisible(self.url, provider == "openai-compatible")
        self.note.clear()
        self._override = bool(provider and environment_key(provider))
        self._unavailable = False
        if provider and not self._override:
            if self._keys is None:
                self._keys = AssistantKeys(get_settings())
            if self._keys.fallback(provider):
                self.note.setText(self.tr("Keys in local settings are stored as plain text."))
            try:
                if provider != "openai-compatible" or self.url.text().strip() == get_settings().assistant_base_url:
                    self.key.setText(self._keys.read(provider))
            except CredentialError:
                self._unavailable = True
                self.note.setText(self.tr("Unlock your system credential store and reopen Preferences."))
        elif self._override:
            self.note.setText(self.tr("Using the API key from the environment."))
        self._update_test_button()
        for widget in (self.key, self.show_key, self.clear_key):
            widget.setEnabled(bool(provider) and not self._override and not self._unavailable)

    def _update_test_button(self) -> None:
        self.test_button.setEnabled(bool(self._provider()) and not self._unavailable and self._test is None)

    def _endpoint_changed(self) -> None:
        # A lock or credential on the saved endpoint belongs only to that URL.
        if self._provider() == "openai-compatible":
            self._load_key()

    def _reveal(self, checked: bool) -> None:
        self.key.setEchoMode(QLineEdit.EchoMode.Normal if checked else QLineEdit.EchoMode.Password)
        self.show_key.setText(self.tr("Hide") if checked else self.tr("Show"))

    def _preset(self, name: str) -> None:
        self.provider.setCurrentIndex(self.provider.findData("openai-compatible"))
        self.url.setText(LOCAL_PRESETS[name])
        self.model.setText("llama3.2" if name == "ollama" else "local-model")
        self.model.setFocus()
        self.model.selectAll()

    def _config(self) -> AssistantConfig | None:
        provider = self._provider()
        if not provider or self._unavailable:
            self.status.setText(self.tr("Choose a provider and check your key settings."))
            return None
        try:
            return configuration(provider, self.model.text(), self.url.text(),
                                 environment_key(provider) or self.key.text().strip())
        except ValueError:
            self.status.setText(self.tr("Enter a model ID without spaces and a valid HTTP or HTTPS base URL."))
            return None

    def save(self, context: OpContext | None) -> bool:
        if not self._dirty:
            return True
        config = None
        if self._provider():
            config = self._config()
            if config is None:
                return False
        try:
            configure_assistant(context, config=config, keys=None if self._override else self._keys)
        except CredentialError:
            self.status.setText(self.tr("Could not save the key. Check your system credential store."))
            return False
        return True

    def _start_test(self) -> None:
        config = self._config()
        if not config:
            return
        if not config.api_key and not config.base_url:
            self.status.setText(self.tr("Enter an API key to connect."))
            return
        self._stale = False
        self.status.setText(self.tr("Connecting…"))
        self.test_button.setEnabled(False)
        future: Future[bool] = Future()
        self._test = future

        def run(snapshot: AssistantConfig) -> None:
            future.set_result(asyncio.run(check_connection(snapshot)))

        threading.Thread(target=run, args=(config,), daemon=True).start()
        self._timer.start(80)

    def _poll(self) -> None:
        if self._test is None or not self._test.done():
            return
        self._timer.stop()
        if not self._stale:
            connected = self._test.result()
            if connected and not get_settings().assistant_onboarded:
                self._dirty = True
            self.status.setText(self.tr("Connected. Save to use this model.") if connected
                                else self.tr("Connection failed. Check the model, key and provider address."))
        self._test = None
        self._update_test_button()
