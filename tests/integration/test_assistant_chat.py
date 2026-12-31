"""Read-only chat through the real Qt window, worker and in-process MCP session."""

from __future__ import annotations

import asyncio
import threading

import pytest
from pydantic_ai.models.function import DeltaToolCall, FunctionModel
from PyQt6.QtWidgets import QGraphicsItem, QGraphicsRectItem, QLabel, QMessageBox, QPushButton

from open_garden_planner.app.application import GardenPlannerApp
from open_garden_planner.config.settings import get_settings
from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.ui.assistant.cards import Message, ToolCard
from open_garden_planner.ui.canvas.items import RectangleItem


@pytest.fixture
def window(qtbot, monkeypatch):
    settings = get_settings()
    settings.show_welcome_on_startup = False
    settings.assistant_provider = "openai-compatible"
    settings.assistant_base_url = "http://localhost:11434/v1"
    settings.assistant_model = "test"
    monkeypatch.setattr(QMessageBox, "question", lambda *_a, **_k: QMessageBox.StandardButton.Discard)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    win.show()
    win._assistant_action.trigger()
    yield win
    win.close()


def test_suggestion_reads_real_bed_without_writes(window, qtbot):
    bed = RectangleItem(100, 100, 200, 100, object_type=ObjectType.RAISED_BED, name="Herbs")
    window.canvas_scene.addItem(bed)
    manager = window.canvas_view.command_manager
    before = manager.undo_depth, manager.redo_depth, window._project_manager.is_dirty, bed.pos()
    calls = []

    async def stream(messages, info):
        calls.append(([tool.name for tool in info.function_tools], str(messages)))
        if len(calls) == 1:
            yield {0: DeltaToolCall(name="list_objects", json_args="{}", tool_call_id="read")}
        else:
            yield "One "
            yield "**bed**."

    window.assistant_host._model = FunctionModel(stream_function=stream)
    dock = window.assistant_dock
    dock.suggestions[0][0].click()
    qtbot.waitUntil(lambda: not dock.running, timeout=20000)
    assert len(calls) == 2 and "Herbs" in calls[-1][1]
    assert all("move_object" not in tools for tools, _ in calls)
    assert not window.assistant_host.writes_enabled
    assert dock.findChild(Message, "answer").body.toPlainText() == "One bed."
    card = dock.findChild(ToolCard)
    assert card.isVisible() and card.badge.text() == card.tr("Read")
    assert not window.canvas_scene.selectedItems()
    assert window.canvas_scene.items().count(bed) == 1
    assert before == (manager.undo_depth, manager.redo_depth, window._project_manager.is_dirty, bed.pos())
    chip = card.findChild(QPushButton, "chip")
    assert chip.text() == "Herbs"
    zoom = window.canvas_view.zoom_factor
    chip.click()
    assert bed.isSelected() and window.canvas_view.zoom_factor != zoom
    assert manager.undo_depth == before[0]
    dock.close()
    window._assistant_action.trigger()
    assert card.isVisible()
    window.assistant_host.on_plan_changed()
    assert dock.welcome.isVisible() and not card.isVisible()


def test_selection_label_counts_only_items_sent_to_assistant(window, qtbot):
    bed = RectangleItem(100, 100, 200, 100, object_type=ObjectType.RAISED_BED, name="Herbs")
    decoration = QGraphicsRectItem(300, 300, 20, 20)
    decoration.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable)
    window.canvas_scene.addItem(bed)
    window.canvas_scene.addItem(decoration)
    bed.setSelected(True)
    decoration.setSelected(True)

    context = window.assistant_host.sample_context()

    assert len(window.canvas_scene.selectedItems()) == 2
    assert context.selection_ids == (str(bed.item_id),)
    assert context.selection_count == 1
    assert window.assistant_dock.plan.text().endswith("1 selected")


def test_stop_during_provider_call(window, qtbot):
    started = threading.Event()

    async def stream(messages, info):
        started.set()
        await asyncio.sleep(30)
        yield "never"

    window.assistant_host._model = FunctionModel(stream_function=stream)
    dock = window.assistant_dock
    dock.suggestions[1][0].click()
    qtbot.waitUntil(started.is_set, timeout=20000)
    dock.stop_button.click()
    qtbot.waitUntil(lambda: not dock.running)
    assert dock.send_button.isVisible() and not dock.stop_button.isVisible()
    assert any(label.text() == dock.tr("Stopped") for label in dock.findChildren(QLabel))
