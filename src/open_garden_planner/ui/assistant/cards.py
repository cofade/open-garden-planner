"""Selectable messages and the read-only tool timeline."""

from __future__ import annotations

import json
import math
from typing import Any

from PyQt6.QtCore import Qt, QTimer, QUrl, pyqtSignal
from PyQt6.QtGui import QResizeEvent, QTextDocument, QTextOption, QTransform
from PyQt6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QTextBrowser,
    QVBoxLayout,
)

from open_garden_planner.assistant.events import ToolCallFinishedEvent, ToolCallStartedEvent
from open_garden_planner.ui.icons import get_pixmap
from open_garden_planner.ui.operations.binding import bind_signal
from open_garden_planner.ui.theme import current_colors, set_compact


def label(text: str, name: str = "") -> QLabel:
    widget = QLabel()
    widget.setTextFormat(Qt.TextFormat.PlainText)
    widget.setText(text)
    widget.setWordWrap(True)
    widget.setObjectName(name)
    return widget


class _Text(QTextBrowser):
    """Model output is untrusted. Never fetch images, files or links."""

    def loadResource(self, _type: int, _name: QUrl) -> Any:
        return None

    def resizeEvent(self, event: QResizeEvent | None) -> None:
        super().resizeEvent(event)
        if event and event.oldSize().width() != event.size().width():
            self.width_changed.emit()

    width_changed = pyqtSignal()


class Message(QFrame):
    def __init__(self, *, user: bool = False) -> None:
        super().__init__()
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.setObjectName("question" if user else "answer")
        self.raw = ""
        self._user = user
        self._complete = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 9, 12, 9)
        layout.setSpacing(4)
        layout.addWidget(label(self.tr("You") if user else self.tr("Garden Assistant"), "speaker"))
        self.body = _Text()
        self.body.setOpenLinks(False)
        self.body.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse |
                                          Qt.TextInteractionFlag.TextSelectableByKeyboard)
        self.body.setWordWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        self.body.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.body.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        doc = self.body.document()
        assert doc is not None
        self.doc = doc
        doc.setDocumentMargin(0)
        self.body.width_changed.connect(self._fit)
        layout.addWidget(self.body)
        self.more = QPushButton()
        self.more.setCheckable(True)
        self.more.hide()
        bind_signal(self.more.toggled, self._fit, view_only="Expands a chat message.")
        layout.addWidget(self.more)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._render)

    def append(self, delta: str) -> None:
        self.raw += delta
        if not self._timer.isActive():
            self._timer.start(40)

    def finish(self, text: str = "") -> None:
        self._timer.stop()
        self.raw = text or self.raw
        self._complete = True
        self._render()

    def _render(self) -> None:
        if self._user:
            self.body.setPlainText(self.raw)
        else:
            features = QTextDocument.MarkdownFeature
            self.doc.setMarkdown(self.raw, features.MarkdownDialectGitHub | features.MarkdownNoHTML)
        self._fit()

    def _fit(self) -> None:
        height = math.ceil(self.doc.size().height()) + 4
        limit = self.body.fontMetrics().lineSpacing() * 12
        long = self._complete and height > limit
        self.more.setVisible(long)
        self.more.setText(self.tr("Show less") if self.more.isChecked() else self.tr("Show more"))
        self.body.setFixedHeight(limit if long and not self.more.isChecked() else height)
        bar = self.body.verticalScrollBar()
        if bar:
            bar.setValue(0)


class ToolCard(QFrame):
    locate = pyqtSignal(str)

    def __init__(self, event: ToolCallStartedEvent) -> None:
        super().__init__()
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.setObjectName("tool")
        self._args = event.args
        self._result: Any = None
        self.box = QVBoxLayout(self)
        heading = QHBoxLayout()
        self.box.addLayout(heading)
        self.state = label("")
        self.state.setFixedSize(20, 20)
        self.state.setAlignment(Qt.AlignmentFlag.AlignCenter)
        heading.addWidget(self.state)
        self._spinner = QTimer(self)
        self._spinner.timeout.connect(self._tick)
        self._icon = ""
        self._step = 0
        self._tick()
        self._spinner.start(110)
        titles = {
            "get_plan_summary": self.tr("Plan overview"),
            "list_objects": self.tr("Plan objects"),
            "get_object": self.tr("Object details"),
            "find_objects": self.tr("Find objects"),
            "list_layers": self.tr("Layers"),
            "get_selection": self.tr("Selection"),
            "search_plant_catalog": self.tr("Plant catalogue"),
            "search_tools": self.tr("Find tools"),
            "get_diagnostics": self.tr("Plan checks"),
        }
        effects = {
            "read": self.tr("Read"), "plan_write": self.tr("Plan change"),
            "file": self.tr("File"), "network": self.tr("Network"),
            "view": self.tr("View"), "app_data": self.tr("App data"),
        }
        heading.addWidget(label(titles.get(event.tool_name, event.tool_name.replace("_", " ").capitalize()),
                                "speaker"), 1)
        self.badge = label(effects.get(event.effect or "", self.tr("Tool")), "badge")
        self.badge.setWordWrap(False)
        heading.addWidget(self.badge)
        self.details = QPushButton(self.tr("Details"))
        set_compact(self.details)
        self.details.setCheckable(True)
        bind_signal(self.details.toggled, self._details, view_only="Shows raw tool input and output.")
        heading.addWidget(self.details)
        self.data = _Text()
        self.data.setFixedHeight(148)
        self.data.hide()
        self.box.addWidget(self.data)

    def _tick(self) -> None:
        frame = get_pixmap("refresh", 14)
        if frame is not None:
            self.state.setPixmap(frame.transformed(
                QTransform().rotate(30 * (self._step % 12)), Qt.TransformationMode.SmoothTransformation,
            ))
        self._step += 1

    def _details(self, visible: bool) -> None:
        if visible:
            self.data.setPlainText(json.dumps({"arguments": self._args, "result": self._result},
                                              indent=2, ensure_ascii=False, default=str))
        self.data.setVisible(visible)

    def _outcome(self, icon: str, description: str) -> None:
        self._spinner.stop()
        self._icon = icon
        self.apply_theme_colors(current_colors())
        self.state.setAccessibleName(description)
        self.state.setToolTip(description)

    def apply_theme_colors(self, colors: dict[str, str]) -> None:
        if self._icon:
            self.state.clear()
            pixmap = get_pixmap(self._icon, 16, colors["text_primary"])
            if pixmap is not None:
                self.state.setPixmap(pixmap)

    def stop(self) -> None:
        self._outcome("cross", self.tr("Stopped"))

    def finish(self, event: ToolCallFinishedEvent, objects: dict[str, str]) -> None:
        self._outcome("check" if event.ok else "warning", self.tr("Completed") if event.ok else self.tr("Failed"))
        self._result = event.result_data if event.ok else event.error
        self._details(self.details.isChecked())
        if not event.ok:
            self.box.addWidget(label(event.error or event.summary, "failure"))
        if objects:
            self._objects = iter(objects.items())
            self._remaining = len(objects)
            self._next = QPushButton(self.tr("More objects"))
            bind_signal(self._next.clicked, self._chips, view_only="Reveals more object links.")
            self.box.addWidget(self._next)
            self._chips()

    def _chips(self) -> None:
        for _ in range(min(4, self._remaining)):
            item_id, title = next(self._objects)
            chip = QPushButton(title.replace("&", "&&"))
            chip.setObjectName("chip")
            chip.setToolTip(self.tr("Show on plan"))
            chip.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            bind_signal(chip.clicked, lambda _, uid=item_id: self.locate.emit(uid), op="set_selection")
            self.box.insertWidget(self.box.count() - 1, chip)
            self._remaining -= 1
        self._next.setVisible(self._remaining > 0)
