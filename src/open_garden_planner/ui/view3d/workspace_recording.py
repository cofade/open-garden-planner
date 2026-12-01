"""The 3D pane's recording notice (#835 review): a camera tour that writes a file is
visible to the owner, who can cancel it, whoever started it.

An agent's ``record_3d_tour`` starts a recording without the Camera Tour dialog, and every
control of the 3D pane refuses ``recording`` while it runs (it drives the clock and the
camera). Without this line the owner saw a pane whose controls did nothing and no way to
stop it. The notice is one line of the pane's notices while ``capture.recording_file`` is
set: what runs, its progress, whether it waits for the view, and a Cancel button that runs
``cancel_3d_recording``, the agent's own cancel. It is not modal: the plan stays usable.

A control refused with ``recording`` points here (``flash``) instead of dropping silently.
"""

from __future__ import annotations

from typing import Any, Final

from PyQt6.QtCore import QCoreApplication, Qt, QTimer, pyqtSignal
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QProgressBar, QToolButton, QVBoxLayout, QWidget

from open_garden_planner.ui.operations.binding import bind_signal

#: How long the notice stays highlighted after a refused control pointed at it.
FLASH_MS: Final = 1500
_FLASH_STYLE: Final = "background-color: palette(highlight); color: palette(highlighted-text);"


class RecordingNotice(QWidget):
    """The line of the pane's notices that says a recording runs, with its Cancel."""

    #: The owner pressed Cancel: run ``cancel_3d_recording``.
    cancel_requested = pyqtSignal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        self._label = QLabel("", self)
        self._label.setTextFormat(Qt.TextFormat.PlainText)
        self._label.setWordWrap(True)
        layout.addWidget(self._label)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        self._progress = QProgressBar(self)
        self._progress.setTextVisible(True)
        row.addWidget(self._progress, 1)
        self._cancel = QToolButton(self)
        self._cancel.setText(self.tr("Cancel Recording"))
        self._cancel.setToolTip(self.tr("Stop the camera tour that is being recorded: an "
                                        "unfinished video is removed, PNG frames written "
                                        "so far stay on disk"))
        self._cancel.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        bind_signal(self._cancel.clicked, self._on_cancel, op="cancel_3d_recording")
        row.addWidget(self._cancel, 0, Qt.AlignmentFlag.AlignTop)
        layout.addLayout(row)
        self._flash_timer = QTimer(self)
        self._flash_timer.setSingleShot(True)
        self._flash_timer.timeout.connect(lambda: self._label.setStyleSheet(""))
        self._problem = ""
        #: frames done when the problem was said: the next frame ends it (it no longer
        #: hides how the run goes on, #835 review r2)
        self._problem_at: int | None = None
        self._done = 0
        self._last_text = ""
        self.hide()

    def _on_cancel(self, _checked: bool = False) -> None:
        self.cancel_requested.emit()

    @staticmethod
    def refusal_messages() -> dict[str, str]:
        """What a refused Cancel says, by ``cancel_3d_recording``'s refusal code (every
        code ``view3d.CANCEL_RECORDING_CODES`` declares, ``test_gui_refusal_messages``)."""
        return {
            "too_late": QCoreApplication.translate(
                "RecordingNotice", "The last frame is already out and the file is being "
                "closed, so the recording can no longer be cancelled."),
            "not_recording": QCoreApplication.translate(
                "RecordingNotice", "No camera tour is being recorded any more."),
            "unavailable": QCoreApplication.translate(
                "RecordingNotice", "3D is not available on this computer."),
        }

    def say_refused(self, code: str) -> None:
        """A Cancel the operation refused: its reason, in the user's language."""
        messages = self.refusal_messages()
        self._problem = messages.get(code, messages["not_recording"])
        self._problem_at = self._done
        self._show_text()

    def _show_text(self) -> None:
        """The refused Cancel's reason (until the next frame) above what the run is doing."""
        text = self._last_text
        self._label.setText(f"{self._problem}\n{text}" if self._problem and text
                            else self._problem or text)

    def refresh(self, capture: Any) -> None:
        """Show what ``capture`` (the pane's capture coordinator) says of its run: shown
        while a recording writes a file, hidden otherwise."""
        if not capture.recording_file:
            # The run ended: nothing of it may carry into the next one (#835 review r3).
            self._problem = ""
            self._problem_at = None
            self._done = 0
            self._flash_timer.stop()
            self._label.setStyleSheet("")
            self.hide()
            return
        done, total = capture.tour_progress or (0, 0)
        self._done = int(done)
        if self._problem and self._problem_at is not None and self._done != self._problem_at:
            self._problem, self._problem_at = "", None   # the run went on: the reason is old
        self._progress.setRange(0, max(1, int(total)))
        self._progress.setValue(min(int(done), max(1, int(total))))
        self._progress.setFormat(self.tr("{done} of {total} frames").format(
            done=int(done), total=int(total)))
        finishing = bool(capture.tour_finishing)
        if finishing:
            text = self.tr("A camera tour is being recorded: the last frame is out and the "
                           "file is being closed.")
        elif capture.tour_paused:
            text = self.tr("A camera tour is being recorded and is paused: it waits until "
                           "the 3D view is shown again. Meanwhile the 3D view's controls "
                           "wait; cancel the recording to use them now.")
        elif capture.held_reading() is not None:
            text = self.tr("A camera tour is being recorded: it moves the plan's date and "
                           "the camera, so the 3D view's controls wait until it has "
                           "finished. Cancel it to use them now.")
        else:
            text = self.tr("A camera tour is being recorded: it moves the camera, so the 3D "
                           "view's controls wait until it has finished. Cancel it to use "
                           "them now.")
        self._cancel.setEnabled(not finishing)
        self._last_text = text
        self._show_text()
        self.show()

    def flash(self) -> None:
        """Draw the eye to the notice: a control was refused because of the recording."""
        if self.isHidden():
            return
        self._label.setStyleSheet(_FLASH_STYLE)
        self._flash_timer.start(FLASH_MS)

    # ── the tests' reads ─────────────────────────────────────────────────────

    @property
    def cancel_button(self) -> QToolButton:
        return self._cancel

    def text(self) -> str:
        return self._label.text()

    @property
    def highlighted(self) -> bool:
        return bool(self._label.styleSheet())
