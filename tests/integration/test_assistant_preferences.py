"""Use the dock's own setup link and a scripted provider in the running app."""

import os
import subprocess
import sys
from pathlib import Path

from pydantic_ai.models.function import FunctionModel
from PyQt6.QtWidgets import QFrame

from open_garden_planner.app.application import GardenPlannerApp
from open_garden_planner.assistant import engine
from open_garden_planner.config.settings import get_settings
from open_garden_planner.ui.assistant.cards import Message
from open_garden_planner.ui.dialogs.preferences_dialog import PreferencesDialog


def test_onboarding_and_provider_switch(qtbot, monkeypatch):
    get_settings().show_welcome_on_startup = False
    window = GardenPlannerApp()
    qtbot.addWidget(window)
    window.show()
    window._assistant_action.trigger()
    dock = window.assistant_dock
    dock.composer.setPlainText("question for only the first provider")
    dock.send_button.click()
    assert dock.findChild(QFrame, "error") and not window.assistant_host.is_busy
    models = []
    histories = []

    async def stream(messages, info):
        histories.append(str(messages))
        yield "Scripted answer"

    def build(config, **kwargs):
        models.append((config.model, config.base_url))
        return FunctionModel(stream_function=stream)

    def choose(dialog):
        assert dialog._tabs.currentIndex() == dialog._assistant_index
        dialog.assistant._preset("lm_studio" if models else "ollama")
        dialog._save_and_accept()
        return dialog.result()

    monkeypatch.setattr(engine, "build_model", build)
    monkeypatch.setattr(PreferencesDialog, "exec", choose)
    dock.setup.click()
    assert get_settings().assistant_onboarded
    assert not dock.setup.isVisible()
    dock.send_button.click()
    qtbot.waitUntil(lambda: not dock.running, timeout=20000)
    assert dock.findChild(Message, "answer").raw == "Scripted answer"
    dock.settings.click()
    assert dock.welcome.isVisible()
    dock.suggestions[0][0].click()
    qtbot.waitUntil(lambda: not dock.running, timeout=20000)
    assert models == [("llama3.2", "http://localhost:11434/v1"), ("local-model", "http://localhost:1234/v1")]
    assert "question for only" in histories[0] and "question for only" not in histories[1]
    # Saving outside a hidden idle dock must release the previous session now.
    dock.close()
    host = window.assistant_host
    assert host._worker._session is not None

    def disable(dialog):
        dialog.assistant.provider.setCurrentIndex(0)
        dialog._save_and_accept()
        return dialog.result()

    monkeypatch.setattr(PreferencesDialog, "exec", disable)
    window._on_preferences()
    assert host._config is None and host._turn_config is None
    assert host._worker._session is None
    assert not dock.isVisible()
    window.close()


def test_opening_app_and_preferences_does_not_load_model_sdks():
    root = Path(__file__).resolve().parents[2]
    script = """
import sys
from scripts.script_isolation import isolate
isolate()
from PyQt6.QtWidgets import QApplication
from open_garden_planner.app.application import GardenPlannerApp
from open_garden_planner.config.settings import get_settings
from open_garden_planner.ui.dialogs.preferences_dialog import PreferencesDialog
app = QApplication([])
get_settings().agent_api_enabled = False
get_settings().assistant_provider = 'google'
window = GardenPlannerApp()
dialog = PreferencesDialog(window)
dialog.show_assistant()
dialog.show()
app.processEvents()
for name in ('pydantic_ai', 'pydantic_ai_harness', 'openai', 'anthropic', 'google.genai'):
    assert not any(m == name or m.startswith(name + '.') for m in sys.modules), name
dialog.close()
window.close()
"""
    subprocess.run([sys.executable, "-c", script], cwd=root, check=True, timeout=60,
                   env={**os.environ, "PYTHONPATH": str(root / "src"), "QT_QPA_PLATFORM": "offscreen"})
