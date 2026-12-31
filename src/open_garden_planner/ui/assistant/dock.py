"""Right-hand conversation view. The app supplies its queued assistant facade."""

from __future__ import annotations

from functools import partial
from typing import Any

from PyQt6.QtCore import QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QKeyEvent
from PyQt6.QtWidgets import (
    QDockWidget,
    QFrame,
    QHBoxLayout,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from open_garden_planner.assistant.config import selected_plan_item_ids
from open_garden_planner.assistant.events import (
    AssistantEvent,
    RunFailedEvent,
    TextDeltaEvent,
    ToolCallFinishedEvent,
    ToolCallStartedEvent,
    TurnFinishedEvent,
)
from open_garden_planner.core.i18n import format_integer
from open_garden_planner.ui.assistant.cards import Message, ToolCard, label
from open_garden_planner.ui.assistant.garden import Garden
from open_garden_planner.ui.assistant.setup import saved_config
from open_garden_planner.ui.icons import get_icon
from open_garden_planner.ui.operations.binding import bind_signal, declare_key
from open_garden_planner.ui.operations.context import OpContext
from open_garden_planner.ui.operations.view_state import set_selection
from open_garden_planner.ui.theme import current_colors, set_compact
from open_garden_planner.ui.widgets.elided_label import ElidedLabel


class Composer(QPlainTextEdit):
    submit = pyqtSignal()

    def keyPressEvent(self, event: QKeyEvent | None) -> None:
        if event and event.key() in (
            declare_key("Composer.keyPressEvent", Qt.Key.Key_Return, view_only="Sends a read-only question."),
            declare_key("Composer.keyPressEvent", Qt.Key.Key_Enter, view_only="Sends a read-only question."),
        ) and not event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            if not event.isAutoRepeat():
                self.submit.emit()
            return
        super().keyPressEvent(event)


class AssistantDock(QDockWidget):
    open_settings = pyqtSignal()

    def __init__(self, host: Any, context: OpContext, parent: QWidget) -> None:
        super().__init__(parent)
        self.setWindowTitle(self.tr("Garden Assistant"))
        self.setObjectName("gardenAssistantDock")
        self.setMinimumWidth(310)
        self.host = host
        self.ctx = context
        self.running = False
        self._active = False
        self._answer: Message | None = None
        self._cards: dict[str, ToolCard] = {}
        self._prompt = ""
        self._follow = True
        panel = QWidget()
        panel.setObjectName("chat")
        self.setWidget(panel)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(10, 4, 10, 10)
        head = QHBoxLayout()
        self.plan = ElidedLabel()
        self.plan.setObjectName("speaker")
        head.addWidget(self.plan, 1)
        head.addWidget(label(self.tr("Read only"), "badge"))
        self.settings = QPushButton()
        set_compact(self.settings)
        self.settings.setToolTip(self.tr("Open settings"))
        self.settings.setAccessibleName(self.tr("Open settings"))
        bind_signal(self.settings.clicked, self.open_settings, view_only="Opens Assistant preferences.")
        head.addWidget(self.settings)
        layout.addLayout(head)
        self.scroll_area = QScrollArea()
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        stream = QWidget()
        self.timeline = QVBoxLayout(stream)
        self.timeline.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.timeline.setContentsMargins(2, 8, 6, 8)
        self.timeline.setSpacing(10)
        self.scroll_area.setWidget(stream)
        bar = self.scroll_area.verticalScrollBar()
        assert bar is not None
        self.bar = bar
        bind_signal(bar.valueChanged, self._scrolled, view_only="Follows chat output only at the bottom.")
        bar.rangeChanged.connect(self._range)
        layout.addWidget(self.scroll_area, 1)
        self._welcome()
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.setFixedHeight(4)
        self.progress.setTextVisible(False)
        self.progress.hide()
        layout.addWidget(self.progress)
        self.composer = Composer()
        self.composer.setObjectName("composer")
        self.composer.setPlaceholderText(self.tr("Ask about your garden…"))
        self.composer.setFixedHeight(84)
        self.composer.setTabChangesFocus(True)
        bind_signal(self.composer.submit, self.send, view_only="Sends a read-only question.")
        layout.addWidget(self.composer)
        footer = QHBoxLayout()
        footer.addWidget(label(self.tr("Shift+Enter for a new line"), "hint"), 1)
        self.send_button = QPushButton(self.tr("Send"))
        self.send_button.setObjectName("primary")
        self.stop_button = QPushButton(self.tr("Stop"))
        self.stop_button.hide()
        bind_signal(self.send_button.clicked, self.send, view_only="Sends a read-only question.")
        bind_signal(self.stop_button.clicked, self.host.cancel, view_only="Stops the assistant turn.")
        footer.addWidget(self.send_button)
        footer.addWidget(self.stop_button)
        layout.addLayout(footer)
        self.host.event_received.connect(self._event)
        self.host.state_changed.connect(self._state)
        self.host.conversation_reset.connect(self._reset)
        self.visibilityChanged.connect(self._visible)
        bind_signal(self.ctx.scene.selectionChanged, self._context, view_only="Refreshes the selection count.")
        self.ctx.project_manager.project_changed.connect(self._context)
        self.apply_theme_colors(current_colors())

    def sizeHint(self) -> QSize:
        return QSize(368, 590)

    def _welcome(self) -> None:
        self.welcome = QWidget()
        box = QVBoxLayout(self.welcome)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(10)
        box.addWidget(Garden())
        box.addWidget(label(self.tr("Explore your garden"), "heading"))
        box.addWidget(label(self.tr(
            "Ask about plants, beds or your selection. I can read this plan and leave everything in place."
        ), "hint"))
        self.setup = QPushButton(self.tr("Set up in Preferences → Assistant"))
        self.setup.setObjectName("primary")
        bind_signal(self.setup.clicked, self.open_settings, view_only="Opens Assistant preferences.")
        box.addWidget(self.setup)
        box.addSpacing(6)
        self.suggestions = []
        for icon, text in (("garden_bed", self.tr("How many beds do I have?")),
                           ("seedling", self.tr("Which plants are in my plan?")),
                           ("plant_search", self.tr("What have I selected?"))):
            button = QPushButton(text)
            button.setObjectName("suggestion")
            button.setMinimumWidth(0)
            button.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            bind_signal(button.clicked, partial(self._suggest, text), view_only="Prepares a read-only question.")
            self.suggestions.append((button, icon))
            box.addWidget(button)
        self.timeline.addWidget(self.welcome)

    def apply_theme_colors(self, colors: dict[str, str]) -> None:
        for button, name in [*self.suggestions, (self.settings, "preferences")]:
            icon = get_icon(name, 19, colors["text_primary"])
            if icon:
                button.setIcon(icon)
        self.setStyleSheet(f"""
            #chat, #chat QScrollArea {{ background: {colors['background']}; }}
            #chat QLabel {{ background: transparent; padding: 0; }}
            #chat #heading {{ font-size: 19px; font-weight: bold; }}
            #chat #speaker {{ font-weight: bold; }}
            #chat #hint {{ color: {colors['text_secondary']}; }}
            #chat #badge, #chat #chip {{ background: {colors['selection']};
                 color: {colors['text_primary']}; border-radius: 9px; padding: 4px 8px; }}
            #chat #suggestion {{ text-align: left; padding: 10px 6px; border-radius: 9px; }}
            #chat #primary {{ background: {colors['accent_hover']}; color: {colors['accent_text']};
                 padding: 8px 14px; font-weight: bold; border-radius: 9px; }}
            #chat #primary:hover, #chat #chip:hover {{ background: {colors['accent']}; color: {colors['accent_text']}; }}
            #chat #question {{ background: {colors['section_header']}; border-radius: 12px; }}
            #chat #answer, #chat #tool {{ background: {colors['surface']};
                 border: 1px solid {colors['border']}; border-radius: 12px; }}
            #chat #error {{ background: {colors['error_bg']}; border-radius: 10px; }}
            #chat QTextBrowser {{ background: transparent; padding: 0; border: 0; }}
            #chat #composer {{ border-radius: 12px; padding: 9px; }}
        """)

    def _visible(self, shown: bool) -> None:
        if shown:
            self.refresh()
            self.composer.setFocus()

    def refresh(self) -> None:
        config = saved_config()
        self.host.configure(config)
        self.setup.setVisible(not self.host.configured)
        self._context()

    def _context(self) -> None:
        if self.isVisible():
            name = self.ctx.project_manager.display_name
            count = len(selected_plan_item_ids(self.ctx.scene.selectedItems()))
            self.plan.setText(self.tr("{plan} · {count} selected").format(plan=name, count=format_integer(count)))

    def _scrolled(self, value: int) -> None:
        self._follow = value >= self.bar.maximum() - 3

    def _range(self, _low: int, high: int) -> None:
        if self._follow:
            self.bar.setValue(high)

    def _reset(self) -> None:
        self._active = False
        self._answer = None
        self._cards.clear()
        self._prompt = ""
        while self.timeline.count() > 1:
            item = self.timeline.takeAt(1)
            if item and (widget := item.widget()):
                widget.hide()
                widget.deleteLater()
        self.welcome.show()
        QTimer.singleShot(0, self._context)

    def _suggest(self, text: str) -> None:
        if self.running:
            return
        self.composer.setPlainText(text)
        self.composer.setFocus()
        if self.host.configured:
            self.send()

    def send(self) -> None:
        prompt = self.composer.toPlainText().strip()
        if not prompt or self.running:
            return
        self._follow = True
        if not self.host.configured:
            self._reset()
            self._error(self.tr("Choose a provider in Preferences → Assistant to start chatting."))
            return
        if not self.host.send(prompt):
            self._error(self.tr("Could not start this turn. Try again."))
            return
        self.welcome.hide()
        self._prompt = prompt
        self._active = True
        self._state("running")
        question = Message(user=True)
        self.timeline.addWidget(question)
        question.finish(prompt)
        self.composer.clear()
        self.composer.setFocus()

    def _state(self, state: str) -> None:
        self.running = state != "idle"
        self.progress.setVisible(self.running)
        self.stop_button.setVisible(self.running)
        self.send_button.setVisible(not self.running)
        if not self.running:
            if self._active:
                self.timeline.addWidget(label(self.tr("Stopped"), "hint"))
            self._active = False
            self._finish_message()
            for card in self._cards.values():
                card.stop()
            self._cards.clear()

    def _finish_message(self, final: str = "") -> None:
        if self._answer is not None:
            self._answer.finish(final)
            self._answer = None

    def _message(self) -> Message:
        if self._answer is None:
            self._answer = Message()
            self.timeline.addWidget(self._answer)
        return self._answer

    def _event(self, event: AssistantEvent) -> None:
        if not self._active:
            return
        if isinstance(event, TextDeltaEvent):
            self._message().append(event.delta)
        elif isinstance(event, ToolCallStartedEvent):
            self._finish_message()
            card = ToolCard(event)
            card.locate.connect(self._locate)
            self._cards[event.call_id] = card
            self.timeline.addWidget(card)
        elif isinstance(event, ToolCallFinishedEvent):
            pending = self._cards.pop(event.call_id, None)
            if pending:
                ids = set(event.affected_item_ids)
                objects = {}
                if ids:
                    for item in self.ctx.scene.items():
                        uid = str(getattr(item, "item_id", ""))
                        if uid in ids:
                            objects[uid] = str(getattr(item, "name", "") or uid[:8])
                pending.finish(event, objects)
        elif isinstance(event, TurnFinishedEvent):
            if event.stop_reason == "completed":
                if event.final_text:
                    self._message()
                self._finish_message(event.final_text)
            else:
                self._finish_message()
                self.timeline.addWidget(label(self.tr("Stopped") if event.stop_reason == "cancelled"
                                              else self.tr("Turn limit reached."), "hint"))
            self._active = False
        elif isinstance(event, RunFailedEvent):
            self._active = False
            self._finish_message()
            self._error(self.tr("The provider did not respond. Try again.") if event.retryable else
                        self.tr("The assistant could not answer. Check your model and credentials."),
                        event.retryable)

    def _error(self, text: str, retry: bool = False) -> None:
        frame = QFrame()
        frame.setObjectName("error")
        box = QVBoxLayout(frame)
        box.addWidget(label(text))
        settings = QPushButton(self.tr("Open settings"))
        bind_signal(settings.clicked, self.open_settings, view_only="Opens Assistant preferences.")
        box.addWidget(settings)
        if retry:
            button = QPushButton(self.tr("Retry"))
            bind_signal(button.clicked, partial(self._suggest, self._prompt),
                        view_only="Repeats a read-only question.")
            box.addWidget(button)
        self.timeline.addWidget(frame)

    def _locate(self, uid: str) -> None:
        if not any(str(getattr(item, "item_id", "")) == uid for item in self.ctx.scene.items()):
            return
        self.ctx.show_plan_tab()
        outcome = set_selection(self.ctx, item_ids=[uid])
        if outcome["selected_ids"]:
            rect = self.ctx.scene.selectedItems()[0].sceneBoundingRect()
            margin = max(30.0, rect.width(), rect.height()) * 0.6
            self.ctx.view.fit_rect_in_view(rect.adjusted(-margin, -margin, margin, margin))
