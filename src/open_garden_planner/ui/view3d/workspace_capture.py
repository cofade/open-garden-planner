"""Director's cut of the 3D workspace: photo mode, camera tours, pictures for an agent
(Phase 17 L6, #390, ADR-072).

All three take their pictures the same way — ``Quick3DHost.capture``, the scene's second
View3D — so a photo, a frame of a video and an agent's picture cannot disagree, and none of
them moves anything the user is looking at. This module decides WHEN a picture may be
taken and what happens to it; ``core/camera_path.py`` knows where a tour goes,
``tour_recorder.py`` how it is rendered, ``video_writer.py`` where its frames go and
``tour_dialog.py`` how the user asks for one.

These are the workspace's only frames besides a click and a growth jump (ADR-060 decision
17, addendum L6): each is someone's own action — the "Save Photo" button, a tour the user
started, an agent's request — and none is taken by a timer of the view's steady state. A
frame of a tour IS paced by a timer, one the user started and can stop.

Photo mode changes how pictures are developed, never what stands in the garden
(``core/scene3d/photo.py``). While it is on, a click in the view sets the focus instead of
selecting: the click is the camera's, and selection has its 2D side.

A tour can be kept in the plan under a name (issue #737, ``core/camera_tours.py``). The plan
owns the list (``ProjectManager.camera_tours``); this coordinator is the dialog's way to it,
and every edit it makes is ONE undo step through the operations an agent's tour tools run
(``save_camera_tour``, ``rename_camera_tour``, ``delete_camera_tour``, #826).
"""

from __future__ import annotations

import contextlib
import logging
import math
from collections.abc import Callable, Mapping
from dataclasses import replace
from datetime import date, datetime
from datetime import time as day_time
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final

from PyQt6.QtCore import QBuffer, QCoreApplication, QIODevice, QObject, Qt, pyqtSignal
from PyQt6.QtGui import QImage
from PyQt6.QtWidgets import (
    QApplication,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMenu,
    QMessageBox,
    QPushButton,
    QSlider,
    QToolButton,
    QWidget,
)

from open_garden_planner.core.camera_path import (
    CameraKey,
    HeldCamera,
    TourFrame,
    TourSpec,
    path_eyes,
)
from open_garden_planner.core.camera_tours import SavedTour
from open_garden_planner.core.measurement_display import length_text
from open_garden_planner.core.operations import OperationRefused
from open_garden_planner.core.plain_text import log_text
from open_garden_planner.core.scene3d.photo import (
    DEFAULT_BLUR,
    EXPOSURE_EV_RANGE,
    GRADES,
    NO_GRADE,
    NO_PHOTO,
    PhotoSettings,
)
from open_garden_planner.ui.operations.binding import bind_action, bind_signal
from open_garden_planner.ui.units_notifier import units_notifier

if TYPE_CHECKING:
    from .tour_dialog import TourDialog
    from .tour_recorder import TourRecorder, TourResult
    from .video_writer import FrameSink

__all__ = ["BLOCKERS", "PHOTO_SIZES", "CaptureRefused", "WorkspaceCaptureCoordinator",
           "capture_commit_need_bytes", "capture_gpu_need_bytes", "capture_need_bytes",
           "fitting_photo_key", "grade_names", "photo_size"]

_LOG: Final = logging.getLogger(__name__)

#: What a photo can be saved at, by key. ``window``: what the view shows, in device pixels.
PHOTO_SIZES: Final = {"window": None, "1080p": (1920, 1080), "1440p": (2560, 1440),
                      "4k": (3840, 2160)}
#: Why no picture can be taken now — ``capture_blocker``'s answers, and their sentences for
#: an agent (English: the MCP surface's language, ADR-034).
BLOCKERS: Final = {
    "not_open": "The 3D view is not open, so there is nothing to render. Ask the user to "
                "switch to 3D or Split (View > Workspace), then call this again. Nothing was "
                "changed.",
    "warming_up": "The 3D view is still warming up (building the plan, its plants or its "
                  "ground). Call this again in a few seconds. Nothing was changed.",
    "recording": "The user is recording a camera tour in the 3D view: the plan's date and "
                 "time are moving. Call this again when it is finished. Nothing was changed.",
    "unavailable": "3D is not available on this computer (no graphics device, or the view "
                   "could not start). Nothing was changed.",
    "memory": "There is not enough graphics memory for a picture of that size right now. Ask "
              "for a smaller one, or call this again later. Nothing was changed.",
    "hidden_view": "The user's own 3D view is hidden behind the plan with work in progress "
                   "(a camera tour dialog or recording, a sun sweep, or a growth jump with "
                   "its way back), so no picture is taken without it. Ask the user to switch to 3D or Split, then call this again. "
                   "Nothing was changed.",
    "device_lost": "The graphics device was lost while the picture was rendered, so it may "
                   "miss parts of the garden and was not used. Call this again in a few "
                   "seconds. Nothing was changed.",
}
#: The capture view's render targets as measured (ADR-072; renderer reference 021): a shown
#: session's pictures held +450 MB at 1080p and +650 MB at 4K, and +130 MB once its targets
#: were given back, so the targets took 320 MB at 2.07 Mpx and 520 MB at 8.29 Mpx. One rate
#: per pixel cannot hold both (154 against 63 B a pixel), so the need is the line through
#: the two points: a fixed part and a part per pixel. Read as MiB, the larger reading.
#: Below 1080p the fixed part (~253 MiB) is EXTRAPOLATED - nothing was measured under 2 Mpx:
#: a 640x360 agent picture asks for ~329 MiB of headroom, a cautious ask on a machine whose
#: commit headroom is small (the PR's known smell: it reads system, not GPU, memory).
TARGETS_MEASURED: Final = ((1920 * 1080, 320 * 2**20), (3840 * 2160, 520 * 2**20))
#: The margin over the measured targets (one session on one card, the RTX 3090).
TARGET_MARGIN: Final = 1.25
#: The readback per pixel: a staging texture, the picture and its converted copy (4 B each),
#: with a margin.
READBACK_BYTES_PER_PIXEL: Final = 16
TARGET_BYTES_PER_PIXEL: Final = ((TARGETS_MEASURED[1][1] - TARGETS_MEASURED[0][1])
                                 / (TARGETS_MEASURED[1][0] - TARGETS_MEASURED[0][0]))
TARGET_BASE_BYTES: Final = TARGETS_MEASURED[0][1] - TARGET_BYTES_PER_PIXEL * TARGETS_MEASURED[0][0]
#: The fixed photo sizes, largest first: where a photo the memory cannot hold falls back.
_FALLBACK_ORDER: Final = ("4k", "1440p", "1080p")
_SLIDER_STEPS: Final = 100
_EV_STEPS_PER_STOP: Final = 10


def _tr(text: str) -> str:
    return QCoreApplication.translate("Workspace", text)


#: What a picture's render targets need, bytes (#809): the measured targets' line with
#: ``TARGET_MARGIN``. They live in the graphics card's memory.
def capture_gpu_need_bytes(size: tuple[int, int]) -> int:
    pixels = int(size[0]) * int(size[1])
    return int(TARGET_MARGIN * (TARGET_BASE_BYTES + TARGET_BYTES_PER_PIXEL * pixels))


#: What the readback needs from system commit, bytes (#809): a staging texture, the
#: picture and its converted copy, with a margin.
def capture_commit_need_bytes(size: tuple[int, int]) -> int:
    pixels = int(size[0]) * int(size[1])
    return int(pixels * READBACK_BYTES_PER_PIXEL)


def capture_need_bytes(size: tuple[int, int]) -> int:
    """What a picture of ``size`` device pixels is expected to take, bytes (#809): the
    measured render targets' line with ``TARGET_MARGIN``, and the readback."""
    return capture_gpu_need_bytes(size) + capture_commit_need_bytes(size)


def _ask_headroom(host: Any, name: str) -> int | None:
    ask = getattr(host, name, None)
    if not callable(ask):
        return None
    try:
        value = ask()
    except Exception as error:  # noqa: BLE001 - "unknown" never stops a picture
        _LOG.debug("memory %s unknown (%s)", name, log_text(error))
        return None
    return int(value) if value is not None else None


def _headrooms(host: Any) -> tuple[int | None, int | None, int | None]:
    """``(gpu, commit, pooled)`` memory limits of ``host``, bytes (#809, #1061).

    A host that separates the graphics card's budget from system commit gets the two
    checked against their own shares. A stand-in host with only ``memory_headroom()``
    keeps the pooled limit ``capture_need_bytes`` was fitted to."""
    gpu = _ask_headroom(host, "gpu_memory_headroom")
    commit = _ask_headroom(host, "commit_headroom")
    if gpu is not None or commit is not None:
        return gpu, commit, None
    pooled = _ask_headroom(host, "memory_headroom")
    return None, None, pooled


def _need_fits(size: tuple[int, int], *, gpu: int | None, commit: int | None,
               pooled: int | None = None) -> bool:
    if pooled is not None:
        return capture_need_bytes(size) <= pooled
    if gpu is not None and commit is not None:
        return (capture_gpu_need_bytes(size) <= gpu
                and capture_commit_need_bytes(size) <= commit)
    if gpu is None:  # software adapter / no DXGI: targets and readback both come from commit
        return commit is None or capture_need_bytes(size) <= commit
    return capture_gpu_need_bytes(size) <= gpu


def _headroom_summary(gpu: int | None, commit: int | None, pooled: int | None) -> str:
    """The free-memory reading for a log line (#1061): pooled or the two shares."""
    if pooled is not None:
        return f"{pooled >> 20} MB"
    parts = [f"GPU {gpu >> 20} MB" if gpu is not None else "GPU unknown",
             f"commit {commit >> 20} MB" if commit is not None else "commit unknown"]
    return ", ".join(parts)


def fitting_photo_key(asked: str, view_size: tuple[float, float], ratio: float,
                      headroom: int | None, *, gpu_headroom: int | None = None,
                      commit_headroom: int | None = None) -> str | None:
    """The photo size key to render for ``asked`` with the free memory (#809, #1061):
    ``asked`` itself when it fits or nothing is known, else the largest fixed size
    below it that fits; None when none does, and None for a ``window`` picture that does
    not fit (a fixed size would frame another picture than the preview). Qt cannot be stopped once its readback
    has no memory (measured: "Failed to create readback staging texture ...
    0x8007000e" and then an access violation), so the picture that cannot be held is
    not asked for. ``headroom`` is a pooled limit; when it is None the GPU and commit
    limits are compared with their own shares of the need."""
    pooled = headroom

    def fits(size: tuple[int, int]) -> bool:
        return _need_fits(size, gpu=gpu_headroom, commit=commit_headroom, pooled=pooled)

    if (pooled is None and gpu_headroom is None and commit_headroom is None) or fits(
            photo_size(asked, view_size, ratio)):
        return asked
    if PHOTO_SIZES[asked] is None:
        # The view's own size: a fixed 16:9 size would frame another picture than the
        # preview shows (ADR-072 decision 5), so it is refused instead.
        return None
    asked_pixels = photo_size(asked, view_size, ratio)
    for key in _FALLBACK_ORDER:
        size = photo_size(key, view_size, ratio)
        if size[0] * size[1] < asked_pixels[0] * asked_pixels[1] and fits(size):
            return key
    return None


def _point(values: Any) -> tuple[float, float, float]:
    east, north, up = values
    return (float(east), float(north), float(up))


def grade_names() -> dict[str, str]:
    """``photo.GRADES`` as the combo names them (translated)."""
    return {NO_GRADE: _tr("No Grade"), "golden": _tr("Golden Hour"), "crisp": _tr("Crisp Day"),
            "cool": _tr("Cool Morning"), "film": _tr("Soft Film"), "mono": _tr("Black and White")}


def photo_size_names() -> dict[str, str]:
    return {"window": _tr("View Size"), "1080p": _tr("Full HD (1920 x 1080)"),
            "1440p": _tr("QHD (2560 x 1440)"), "4k": _tr("4K (3840 x 2160)")}


def photo_size(key: str, view_size: tuple[float, float], ratio: float) -> tuple[int, int]:
    """The picture a size key means: for ``window`` what the view shows in device pixels."""
    size = PHOTO_SIZES[key]
    if size is not None:
        return size
    return (max(16, round(view_size[0] * ratio)), max(16, round(view_size[1] * ratio)))


class CaptureRefused(RuntimeError):
    """No picture can be taken now. ``code``: a key of ``BLOCKERS``; the text is that
    sentence, ready for an agent."""

    def __init__(self, code: str) -> None:
        super().__init__(BLOCKERS[code])
        self.code = code


class WorkspaceCaptureCoordinator(QObject):
    """Photo mode, the tours and the agent's pictures (module docstring)."""

    #: A tour is about to drive the sim clock: whoever else plays it must stop.
    clock_wanted = pyqtSignal()
    #: Photo mode went on or off.
    photo_mode_changed = pyqtSignal(bool)
    #: The plan's saved tours changed: one was saved, renamed or deleted, an undo or a
    #: redo put the list back, or another plan came with its own.
    tours_changed = pyqtSignal()
    #: A run started or ended, made progress, paused or resumed, or reached its last
    #: frame (#835): the pane's recording notice says what is.
    tour_state_changed = pyqtSignal()

    def __init__(self, get_host: Callable[[], Any], get_controller: Callable[[], Any],
                 get_look: Callable[[], Any], get_clock: Callable[[], Any],
                 get_camera: Callable[[], Any], get_camera_now: Callable[[], tuple[Any, Any, float]],
                 forge_pending: Callable[[], int], is_pane_showing: Callable[[], bool],
                 view_state: Callable[[], str], ground_point: Callable[[float, float], Any],
                 default_path: Callable[[str], str], fly_path: Callable[..., None],
                 is_walking: Callable[[], bool], parent: QWidget,
                 flight_heights: Callable[[Any], Mapping[str, float | tuple[float, float]]] | None = None,
                 aim_lamps: Callable[[Any], None] | None = None,
                 serve_agent: Callable[[], str | None] | None = None,
                 agent_eyes: Callable[[Any], None] | None = None,
                 agent_default_shot: Callable[[tuple[int, int]], Any] | None = None,
                 agent_pictured: Callable[[], None] | None = None,
                 operate: Callable[..., Any] | None = None) -> None:
        super().__init__(parent)
        #: The workspace's way to an operation (``Workspace._run_operation``, #835): the
        #: Capture menu, the photo row and the Save Photo button run the operations the
        #: agent's tools run. None: a coordinator built on its own, whose controls do nothing.
        self._operate = operate or (lambda _name, **_params: None)
        self._get_host = get_host
        self._get_controller = get_controller
        self._get_look = get_look
        self._get_clock = get_clock
        self._get_camera = get_camera
        self._get_camera_now = get_camera_now
        self._forge_pending = forge_pending
        self._is_pane_showing = is_pane_showing
        self._view_state = view_state
        self._ground_point = ground_point
        self._is_walking = is_walking
        self.default_path = default_path
        self._fly_path = fly_path
        #: #1225 review: each plant's tallest height over a date tour's range, so the LOD
        #: does not follow growth under fixed eyes (``Workspace._flight_heights``)
        self._flight_heights: Callable[
            [Any], Mapping[str, float | tuple[float, float]]
        ] = (
            flight_heights or (lambda _spec: {}))
        #: The garden lights that light follow a picture's own camera target (#687;
        #: ``WorkspaceLivingCoordinator.aim_lamps``); None gives the view's back.
        self._aim_lamps: Callable[[Any], None] = aim_lamps or (lambda _target: None)
        #: #736 (ADR-034 addendum): the workspace's way to run its pipeline for an agent
        #: while only the plan is shown (``Workspace.serve_agent``; None: it runs), the
        #: agent camera's own plant detail (``ForgeWorker.agent_eyes``, upgrade only) and
        #: the camera of a picture without one before the owner framed this document
        self._serve_agent: Callable[[], str | None] = serve_agent or (lambda: "not_open")
        self._agent_eyes: Callable[[Any], None] = agent_eyes or (lambda _eyes: None)
        self._agent_default_shot: Callable[[tuple[int, int]], Any] = (
            agent_default_shot or (lambda _size: None))
        self._agent_served = False   # the last request's pipeline runs (shown or unseen)
        #: an agent's picture was taken: the owner's "preparing" notice goes
        self._agent_pictured: Callable[[], None] = agent_pictured or (lambda: None)
        self._parent = parent
        self._settings: PhotoSettings = NO_PHOTO
        self._photo_on = False
        self._focus_pending = False
        self._recorder: TourRecorder | None = None
        #: The recorder runs for a file (not a preview), and where it stands (#835): what an
        #: agent reads to ask "is it done?" - frames done and in all - and how the last one
        #: ended. Kept as numbers only: the writer's own message names the file.
        self._recording_file = False
        self._tour_progress: tuple[int, int] | None = None
        self._last_tour: tuple[bool, bool, int, int, str] | None = None
        #: A date tour's clock restore needs one more scene pass before the flight may
        #: end: until then the owner's live LOD memory must not see the tour's dates
        #: (#1225 review round 9).
        self._tour_date_range: tuple[Any, Any] | None = None
        self._flight_end_check: Callable[[Any], None] | None = None
        self._flight_failed_check: Callable[[str], None] | None = None
        self._flight_end_token: object | None = None
        #: The run waits for a view that gives no frame (the pane is hidden), and the
        #: run's last frame is out (too late to cancel) - what the notice and an agent read.
        self._tour_paused = False
        self._tour_finishing = False
        self._clock_hold: datetime | None = None
        self._tour_holds_utc = False
        self._tour_utc_time: day_time | None = None
        self._tour_size: tuple[int, int] = (16, 16)
        self._tour_still = False   # a held camera's tour fits its shadows (#734)
        self._dialog: TourDialog | None = None
        #: The app's operation context (``connect_tours``): the plan whose saved tours the
        #: dialog shows and the undo stack their edits go through. None: none can be kept.
        self._tour_context: Any = None
        #: A dialog whose engine stopped while its file was still closing. It is not the
        #: session's any more; it is forgotten when it really closes.
        self._dialog_closing: TourDialog | None = None
        #: The engine is there: the Tour action follows it and the closing-dialog latch.
        self._engine_enabled = False
        self._row: QWidget | None = None
        #: The last photo was saved smaller than asked for, for want of memory (#809):
        #: ``(asked key, used key)``; None when it was not.
        self.photo_fallback: tuple[str, str] | None = None
        self._size_combo: QComboBox | None = None
        self._grade_combo: QComboBox | None = None
        self._exposure: QSlider | None = None
        self._vignette: QSlider | None = None
        self._blur: QSlider | None = None
        self._focus_label: QLabel | None = None
        self._button: QToolButton | None = None
        self.photo_action = bind_action(_tr("P&hoto Mode"), op="set_3d_photo_mode", parent=parent)
        self.photo_action.setCheckable(True)
        self.photo_action.setEnabled(False)
        self.photo_action.setStatusTip(_tr("Develop the view like a photo and save it, up to 4K"))
        self.photo_action.setToolTip(_tr(
            "Exposure, colour grade, vignette and a click to set the focus. Changes how the "
            "picture looks, never what stands in the garden."))
        bind_signal(self.photo_action.triggered, self._on_photo_action, op="set_3d_photo_mode")
        self.tour_action = bind_action(
            _tr("Camera &Tour..."), view_only="opens the Camera Tour dialog; its own buttons "
            "start and stop the recording", parent=parent)
        self.tour_action.setEnabled(False)
        self.tour_action.setStatusTip(_tr(
            "Fly a camera through the garden and save it as a video or a PNG sequence"))
        bind_signal(self.tour_action.triggered, self.open_tour_dialog,
                    view_only="opens the Camera Tour dialog; its own buttons start and stop a recording")
        units_notifier().changed.connect(self._say_focus)

    # ── the controls ─────────────────────────────────────────────────────────

    def _on_photo_action(self, checked: bool = False) -> None:
        self._operate("set_3d_photo_mode", on=bool(checked))
        self.photo_action.setChecked(self._photo_on)   # a refusal leaves photo mode as it was

    def build_controls(self, strip: QWidget, layout: Any) -> QToolButton:
        """The "Capture" button with its menu, added to the 3D pane's strip."""
        button = QToolButton(strip)
        button.setText(_tr("Capture"))
        button.setAutoRaise(True)
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        button.setProperty("menuChevron", True)   # its arrow beside the text (ui/theme.py)
        menu = QMenu(button)
        menu.addAction(self.photo_action)
        menu.addAction(self.tour_action)
        button.setMenu(menu)
        layout.addWidget(button)
        self._button = button
        return button

    def build_photo_row(self, parent: QWidget, layout: Any) -> QWidget:
        """Photo mode's controls: one more line of the pane's notices, hidden until it is on
        (nothing overlays the 3D view, ADR-060)."""
        row = QWidget(parent)
        line = QHBoxLayout(row)
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(6)

        def slider(name: str, low: int, high: int, value: int, tip: str) -> QSlider:
            label = QLabel(name, row)
            label.setTextFormat(Qt.TextFormat.PlainText)
            line.addWidget(label)
            widget = QSlider(Qt.Orientation.Horizontal, row)
            widget.setRange(low, high)
            widget.setValue(value)
            widget.setFixedWidth(90)
            widget.setToolTip(tip)
            bind_signal(widget.valueChanged, self._on_controls_changed, op="set_3d_photo_mode")
            line.addWidget(widget)
            return widget

        low_ev, high_ev = EXPOSURE_EV_RANGE
        self._exposure = slider(_tr("Exposure"), round(low_ev * _EV_STEPS_PER_STOP),
                                round(high_ev * _EV_STEPS_PER_STOP), 0,
                                _tr("Brighter or darker, in photographers' stops"))
        self._vignette = slider(_tr("Vignette"), 0, _SLIDER_STEPS, 0,
                                _tr("Darken the corners of the picture"))
        self._blur = slider(_tr("Blur"), 0, _SLIDER_STEPS, 0,
                            _tr("How far out of focus everything else goes. Click the view to "
                                "choose what stays sharp."))
        grade = QComboBox(row)
        names = grade_names()
        for key in GRADES:
            grade.addItem(names[key], key)
        grade.setToolTip(_tr("A colour grade for the whole picture"))
        bind_signal(grade.currentIndexChanged, self._on_controls_changed, op="set_3d_photo_mode")
        line.addWidget(grade)
        self._grade_combo = grade
        focus = QLabel(_tr("Click the view to set the focus"), row)
        focus.setTextFormat(Qt.TextFormat.PlainText)
        line.addWidget(focus)
        self._focus_label = focus
        line.addStretch(1)
        size = QComboBox(row)
        sizes = photo_size_names()
        for key in PHOTO_SIZES:
            size.addItem(sizes[key], key)
        size.setCurrentIndex(size.findData("4k"))
        size.setToolTip(_tr("The size of the saved picture. The other sizes keep the view's "
                            "height in the picture and show more or less at the sides."))
        line.addWidget(size)
        self._size_combo = size
        save = QPushButton(_tr("Save Photo..."), row)
        bind_signal(save.clicked, self.save_photo, op="save_3d_photo")
        line.addWidget(save)
        row.hide()
        layout.addWidget(row)
        self._row = row
        return row

    def set_enabled(self, enabled: bool, *, keep_closed_dialog: bool = False) -> None:
        """The engine is there (or gone): the actions follow. ``keep_closed_dialog``
        (#736): the engine is only being swapped for an agent's unseen one - a tour
        dialog the owner CLOSED (its unsaved tour lives in it) is kept for the next
        engine instead of being forgotten."""
        # if the settings wait for the new plan's framing, they must not outlive the engine
        self._focus_pending = False
        self._engine_enabled = bool(enabled)
        self.photo_action.setEnabled(enabled)
        self.tour_action.setEnabled(enabled and self._dialog_closing is None)
        if not enabled:
            self.cancel_recording()
            self.set_photo_mode(False)
            dialog = self._dialog
            if keep_closed_dialog and dialog is not None and not dialog.isVisible():
                dialog = None   # closed: nothing of it is the old engine's
            if dialog is not None:
                # A dialog the user closed stays for the session (an unsaved tour lives in it);
                # one the engine stops is the old engine's and is forgotten when it has
                # really closed. Otherwise a Tour action could open a twin beside it.
                dialog.close_for_shutdown()
                still_open = dialog.isVisible()
                dialog.hide()
                self._dialog = None
                if still_open:
                    self._dialog_closing = dialog

    def document_changed(self) -> None:
        """Another plan: a recording stops, and the focused point was a point of the old one.

        The new plan's camera is not framed until its first pass reaches the engine, so the
        focus is not re-established here. ``document_shown`` does that, once the camera is in
        place; until then the view is the view, and the label says what is happening."""
        self.cancel_recording()
        if self._dialog is not None:
            self._dialog.document_changed()   # #737: its draft was a path through the old plan
        if self._photo_on or self._settings.focus_scene is not None:
            self._settings = replace(self._settings, focus_scene=None)
            self._focus_pending = True
            if self._photo_on:
                self._apply(NO_PHOTO)
            self._say_focus()

    def document_shown(self) -> None:
        """The new document's first pass is in the engine and its camera is framed: give the
        blur kept from the old plan the point of the new one (or keep no point with no blur)."""
        if not self._focus_pending:
            return
        self._focus_pending = False
        self.set_settings(self._settings)
        self._say_focus()   # with photo mode off the label was still the pending sentence

    # ── photo mode ───────────────────────────────────────────────────────────

    @property
    def photo_mode(self) -> bool:
        return self._photo_on

    @property
    def photo_row_open(self) -> bool:
        """Its controls have a line of the pane's notices (``_refresh_notices``)."""
        return self._row is not None and not self._row.isHidden()

    @property
    def settings(self) -> PhotoSettings:
        """The photo settings the controls say."""
        return self._settings

    def set_photo_mode(self, on: bool) -> None:
        """Turn photo mode on or off. Off, the view is the view again; the settings wait
        for the next time, except the focused point, which was only true of this view."""
        on = bool(on)
        self.photo_action.setChecked(on)
        if on == self._photo_on:
            return
        self._photo_on = on
        if self._row is not None:
            self._row.setVisible(on)
        if not on:
            self._settings = replace(self._settings, focus_scene=None)
            self._say_focus()
            self._apply(NO_PHOTO)
        else:
            self.set_settings(self._settings)   # the blur kept from last time gets a point again
        self.photo_mode_changed.emit(on)

    def set_settings(self, settings: PhotoSettings) -> None:
        """What the controls do; a test's way in.

        THE one place the invariant "blur above 0 in photo mode implies a focused point"
        is enforced: ``_on_controls_changed``, ``set_photo_mode``, ``_focus_on`` and the
        new plan's ``document_shown`` all come through here. Without a point Qt has no
        depth to measure from, so the blur slider did nothing until the view was clicked
        (manual test of #390).

        While a new plan's framing is pending, settings are stored and applied later:
        focusing them on the old camera now would pin the blur to the plan that is going
        away."""
        self._settings = settings
        self._sync_controls(settings)
        if self._focus_pending:
            return
        if self._photo_on:
            settings = self._with_a_focus(settings)
            self._settings = settings
            self._apply(settings)
            self._say_focus()

    def _sync_controls(self, settings: PhotoSettings) -> None:
        """The row's sliders and grade say what the settings say, when something else
        changed them (the agent's ``set_3d_photo_mode``, #835) - without a signal."""
        for slider, value in ((self._exposure, round(settings.exposure_ev * _EV_STEPS_PER_STOP)),
                              (self._vignette, round(settings.vignette * _SLIDER_STEPS)),
                              (self._blur, round(settings.blur * _SLIDER_STEPS))):
            if slider is not None and slider.value() != value:
                slider.blockSignals(True)
                slider.setValue(value)
                slider.blockSignals(False)
        combo = self._grade_combo
        if combo is not None and combo.currentData() != settings.grade:
            combo.blockSignals(True)
            combo.setCurrentIndex(max(0, combo.findData(settings.grade)))
            combo.blockSignals(False)

    def _apply(self, settings: PhotoSettings) -> None:
        host = self._get_host()
        if host is None:
            return
        try:
            host.set_photo(settings)
        except Exception as error:  # noqa: BLE001 - a dead engine must not take the app down
            _LOG.error("Photo mode: the engine refused the settings (%s: %s)",
                       type(error).__name__, log_text(error))

    def _on_controls_changed(self, *_arguments: object) -> None:
        if self._exposure is None or self._vignette is None or self._blur is None:
            return
        grade = self._grade_combo.currentData() if self._grade_combo is not None else NO_GRADE
        # the operation sets them (it adds the focus a blur needs, applies it)
        result = self._operate("set_3d_photo_mode", on=self._photo_on,
                               exposure_ev=self._exposure.value() / _EV_STEPS_PER_STOP,
                               vignette=self._vignette.value() / _SLIDER_STEPS,
                               blur=self._blur.value() / _SLIDER_STEPS,
                               grade=str(grade or NO_GRADE))
        if result is None:   # refused (a recording runs): the row says what is in force
            self._sync_controls(self._settings)

    def _with_a_focus(self, settings: PhotoSettings) -> PhotoSettings:
        """``settings``, with a point in focus if there is blur and none was picked.

        Walking aims 100 cm ahead of the eye, into mid-air (``walk.py``
        ``LOOK_DISTANCE_CM``): that point is behind the walker after a few steps, so the
        ground point under the view's centre is used instead. A camera that cannot answer
        at all gives up the blur rather than a setting that cannot be applied."""
        if settings.blur <= 0.0 or settings.focus_scene is not None:
            return settings
        point = self._focus_default()
        if point is None:
            return replace(settings, blur=0.0)
        return replace(settings, focus_scene=point)

    def _focus_default(self) -> tuple[float, float, float] | None:
        """Where a blur focuses when nothing was clicked: the ground under the walker, or
        what the camera looks at."""
        if self._is_walking():
            host = self._get_host()
            size = host.view_size() if host is not None else None
            if size is not None:
                ground = self._ground_point(size[0] / 2.0, size[1] / 2.0)
                if ground is not None:
                    return (float(ground[0]), float(ground[1]), 0.0)
        target = self._get_camera_now()[1]
        return _point(target)

    def _say_focus(self) -> None:
        label = self._focus_label
        if label is None:
            return
        if self._focus_pending:
            label.setText(_tr("The focus moves to the new plan when it is shown"))
            return
        point = self._settings.focus_scene
        if point is None:
            label.setText(_tr("Click the view to set the focus"))
            return
        eye = self._get_camera_now()[0]
        label.setText(_tr("Focus {distance} away").format(
            distance=length_text(math.dist(eye, point))))

    def take_click(self, hit: object) -> bool:
        """A click in the view (``OrbitInput.picked``): photo mode takes it for the focus.
        A miss (the ground, the sky) is for ``take_ground_click``. True: it was ours."""
        if not self._photo_on:
            return False
        point = getattr(hit, "point", None)
        if point is not None:
            self._focus_on(_point(point))
        return True

    def take_ground_click(self, x: float, y: float) -> bool:
        """A click that hit no item: the point on the ground under it, if the ray meets the
        ground at all (the sky does not)."""
        if not self._photo_on:
            return False
        point = self._ground_point(x, y)
        if point is not None:
            self._focus_on((float(point[0]), float(point[1]), 0.0))
        return True

    def _focus_on(self, point: tuple[float, float, float]) -> None:
        self._focus_pending = False   # a click is the user's own point, valid now
        settings = replace(self._settings, focus_scene=point)
        if settings.blur <= 0.0 and self._blur is not None:
            # a focus with nothing out of focus would do nothing: give it a blur to start with
            settings = replace(settings, blur=DEFAULT_BLUR)
            self._settings = settings
            self._blur.blockSignals(True)
            self._blur.setValue(round(DEFAULT_BLUR * _SLIDER_STEPS))
            self._blur.blockSignals(False)
        self.set_settings(settings)
        self._say_focus()

    def save_photo(self) -> None:
        """The "Save Photo" button: ask where, then run ``save_3d_photo``, the operation the
        agent's tool runs (#835). Says what went wrong, in the user's language."""
        host = self._get_host()
        if host is None:
            return
        name = "garden-photo.png"
        path, _ = QFileDialog.getSaveFileName(
            self._parent, _tr("Save Photo"), self.default_path(name),
            _tr("PNG image (*.png);;JPEG image (*.jpg)"))
        if not path:
            return
        key = str(self._size_combo.currentData()) if self._size_combo is not None else "4k"
        refusals: list[str] = []
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            result = self._operate("save_3d_photo", on_refused=refusals.append,
                                   file_path=path, size=key, while_busy=True)
        except Exception as error:  # noqa: BLE001 - a failed picture must not take the app down
            _LOG.error("Photo mode: the picture failed (%s: %s)", type(error).__name__,
                       log_text(error))
            self._warn(_tr("The picture could not be made: {error}").format(error=error))
            return
        finally:
            QApplication.restoreOverrideCursor()
        if result is None:
            self._warn_photo_refusal(refusals[0] if refusals else "", path)
            return
        if self.photo_fallback is not None:
            asked, used = self.photo_fallback
            names = photo_size_names()
            self._warn(_tr("There was not enough graphics memory for {asked}, so the photo "
                           "was saved at {used}.").format(asked=names.get(asked, asked),
                                                           used=names.get(used, used)))

    @staticmethod
    def photo_refusal_messages(path: str = "") -> dict[str, str]:
        """What a refused Save Photo says, by the operation's refusal code: one text for
        every code ``view3d.SAVE_PHOTO_CODES`` declares (``test_gui_refusal_messages``)."""
        hidden = _tr("The 3D view is not visible right now. Bring it back and try again.")
        return {
            "memory": _tr("There is not enough graphics memory for a photo right now. "
                          "Close other programs that use the graphics card, or choose a "
                          "smaller size. Nothing was saved."),
            "device_lost": _tr("The graphics device was lost while the photo was taken, so "
                               "it could miss parts of the garden. Nothing was saved; try "
                               "again."),
            "write_failed": _tr("The picture could not be saved to {path}.").format(path=path),
            "bad_path": _tr("The folder for {path} does not exist. Choose another folder."
                            ).format(path=path),
            "bad_size": _tr("This photo size is not available. Choose another size."),
            "recording": _tr("A camera tour is being recorded. Save the photo when it has "
                             "finished, or cancel the recording in the 3D view first."),
            "warming_up": _tr("The 3D view is still preparing its picture. Try again in a "
                              "moment."),
            "unavailable": _tr("3D is not available on this computer, so no photo can be "
                               "taken."),
            "not_open": hidden,
            "hidden_view": hidden,
        }

    def _warn_photo_refusal(self, code: str, path: str) -> None:
        """What a refused Save Photo says, by the operation's refusal code."""
        messages = self.photo_refusal_messages(path)
        self._warn(messages.get(code, messages["not_open"]))

    def write_photo(self, path: Path, size_key: str = "4k") -> bool:
        """Render the view at a size key and write it; False when the file could not be
        written. ``HostStateError`` when no frame can be had right now, ``CaptureRefused``
        when there is no view (``not_open``) or not memory enough for even the smallest
        fixed size (``memory``), ``CaptureIncomplete`` when the picture cannot be trusted
        to show the whole garden — nothing is written then (#809).

        The memory is looked at first (#809): a size it cannot hold falls back to the
        largest one it can, and ``photo_fallback`` says ``(asked, used)``."""
        host = self._get_host()
        if host is None:
            raise CaptureRefused("not_open")
        self.photo_fallback = None
        ratio = float(host.device_pixel_ratio())
        gpu, commit, pooled = _headrooms(host)
        key = fitting_photo_key(size_key, host.view_size(), ratio, pooled,
                                gpu_headroom=gpu, commit_headroom=commit)
        if key is None:
            _LOG.warning("Photo mode: %s needs %d MB GPU and %d MB commit, %s free: refused",
                         size_key, capture_gpu_need_bytes(photo_size(size_key, host.view_size(), ratio)) >> 20,
                         capture_commit_need_bytes(photo_size(size_key, host.view_size(), ratio)) >> 20,
                         _headroom_summary(gpu, commit, pooled))
            raise CaptureRefused("memory")
        if key != size_key:
            _LOG.warning("Photo mode: %s needs more memory than is free (%s); %s instead",
                         size_key, _headroom_summary(gpu, commit, pooled), key)
            self.photo_fallback = (size_key, key)
        size = photo_size(key, host.view_size(), ratio)
        # #734: a photo's camera holds still, so its shadow map is fitted to the casters
        image = host.capture(size, label="photo", fitted_shadows=True)
        self._describe(image)
        return bool(image.save(str(path)))

    def _describe(self, image: QImage) -> None:
        """What the picture shows, inside the file: the plan's date is a claim (truth gate
        "Date"), and a photo leaves the app without the app around it."""
        clock = self._get_clock()
        image.setText("Software", "Open Garden Planner")
        if clock is not None:
            image.setText("Creation Time", clock.wall.isoformat(timespec="minutes"))

    def _warn(self, text: str) -> None:
        QMessageBox.warning(self._parent, _tr("Capture"), text)

    # ── camera tours ─────────────────────────────────────────────────────────

    def open_tour_dialog(self) -> None:
        if self._dialog_closing is not None:
            return   # the engine stopped; that dialog is closing its file, not a session
        if self._dialog is None:
            from .tour_dialog import TourDialog

            self._dialog = TourDialog(self, self._parent)
            dialog = self._dialog
            dialog.closed.connect(lambda dialog=dialog: self._on_dialog_closed(dialog))
        self._dialog.show()
        self._dialog.raise_()
        self._dialog.activateWindow()

    def _on_dialog_closed(self, dialog: Any) -> None:
        """The engine stopped this dialog: forget it once it has really closed. A dialog the
        user closed is kept - a tour that was not saved in the plan lives in the dialog."""
        if self._dialog_closing is dialog:
            self._dialog_closing = None
            if self._engine_enabled:
                self.tour_action.setEnabled(True)

    @property
    def dialog(self) -> TourDialog | None:
        return self._dialog

    def tour_dialog_in_use(self) -> bool:
        """A tour dialog is OPEN on screen (or still closing its file), or a tour is
        recording (#736): the owner is using it now. A dialog the owner closed is not."""
        for dialog in (self._dialog, self._dialog_closing):
            if dialog is not None and dialog.isVisible():
                return True
        return self._dialog_closing is not None or self.recording

    # ── tours kept in the plan (#737) ────────────────────────────────────────

    def connect_tours(self, context: Any) -> None:
        """The app's operation context (``AgentHost.op_context``): the plan that keeps the
        tours and the undo stack every edit of them goes through, as the agent's tools do.
        Without this call the dialog offers no saved tours."""
        self._tour_context = context
        context.project_manager.camera_tours_changed.connect(self._on_plan_tours_changed)

    def _on_plan_tours_changed(self, _tours: object) -> None:
        self.tours_changed.emit()

    @property
    def tours_connected(self) -> bool:
        return self._tour_context is not None

    def saved_tours(self) -> tuple[SavedTour, ...]:
        """The plan's saved tours, in the order they were saved."""
        if self._tour_context is None:
            return ()
        tours: tuple[SavedTour, ...] = self._tour_context.project_manager.camera_tours
        return tours

    def save_tour(self, tour: SavedTour) -> str | None:
        """Keep ``tour`` in the plan, in place of one of its name if there is one (the
        dialog has asked): one undo step. The refusal's code, or None when it is kept
        (``unchanged`` too: the plan already keeps exactly this tour)."""
        from open_garden_planner.ui.operations.view3d import save_camera_tour

        try:
            save_camera_tour(self._tour_context, **tour.to_dict(), replace=True)
        except OperationRefused as refused:
            return None if refused.code == "unchanged" else refused.code
        return None

    def rename_tour(self, name: str, new_name: str) -> str | None:
        """One undo step; the refusal's code, or None when renamed."""
        from open_garden_planner.ui.operations.view3d import rename_camera_tour

        try:
            rename_camera_tour(self._tour_context, name=name, new_name=new_name)
        except OperationRefused as refused:
            return refused.code
        return None

    def delete_tour(self, name: str) -> str | None:
        """One undo step; the refusal's code, or None when deleted."""
        from open_garden_planner.ui.operations.view3d import delete_camera_tour

        try:
            delete_camera_tour(self._tour_context, name=name)
        except OperationRefused as refused:
            return refused.code
        return None

    @property
    def recording(self) -> bool:
        return self._recorder is not None

    @property
    def recording_file(self) -> bool:
        """A recording that writes a file runs (a preview does not count, #835)."""
        return self._recorder is not None and self._recording_file

    @property
    def tour_progress(self) -> tuple[int, int] | None:
        """``(frames done, frames in all)`` of the run in progress; None without one."""
        return self._tour_progress if self._recorder is not None else None

    @property
    def tour_paused(self) -> bool:
        """The run in progress waits because the 3D view gives no frame (its pane is
        hidden: another tab, Plan mode, a minimised window); False without a run."""
        return self._recorder is not None and self._tour_paused

    def view_showing(self) -> bool:
        """The 3D pane is on screen (a recording takes frames only then)."""
        return bool(self._is_pane_showing())

    @property
    def tour_finishing(self) -> bool:
        """The run's last frame is out and the file is closing: too late to cancel."""
        return self._recorder is not None and self._tour_finishing

    @property
    def last_tour(self) -> tuple[bool, bool, int, int, str] | None:
        """How the last run ended: ``(ok, cancelled, frames, unsettled, reason)``, the
        reason a code of ``TourResult.reason``; None before one."""
        return self._last_tour

    def camera_key(self) -> CameraKey:
        """The view's camera as a tour's key (walking: the walker's eye)."""
        eye, target, fov = self._get_camera_now()
        return CameraKey(_point(eye), _point(target), float(fov))

    def orbit_pose(self) -> Any:
        """Where a drone orbit starts: the orbit camera's own pose."""
        camera = self._get_camera()
        return camera.pose

    def plan_date(self) -> date:
        clock = self._get_clock()
        return clock.plan_date if clock is not None else date.today()

    def reduced_motion(self) -> bool:
        """Whether the look asks for reduced motion (the system setting or Preferences)."""
        look = self._get_look()
        return bool(look is not None and look.reduced_motion)

    def owner_plan_date(self) -> date | None:
        """The plan date an agent must see while a tour is moving the clock: the owner's,
        not the frame's."""
        moment = self._clock_hold
        return moment.date() if moment is not None else None

    def held_reading(self) -> datetime | None:
        """The wall reading a clock-moving tour will put back; ``None`` without one
        (``core/showcase_moment.InnerClockHold``)."""
        return self._clock_hold

    def rebase_hold(self) -> None:
        """The open document was replaced, or left its showcase, while a tour holds the
        clock: what the tour puts back is the reading the document has NOW (#795).

        The showcase is the outer holder of "the user's reading" and writes the clock for
        the new document; this inner hold follows it, so the tour's finish cannot put the
        old document's reading (an example's moment) onto the plan that is open by then.
        A tour that holds nothing has nothing to follow.
        """
        clock = self._get_clock()
        if self._clock_hold is not None and clock is not None:
            self._clock_hold = clock.wall

    def start_tour(self, spec: TourSpec, size: tuple[int, int], writer: FrameSink, *,
                   realtime: bool = False) -> TourRecorder:
        """Render ``spec`` at ``size`` into ``writer``. The caller connects the recorder's
        signals before the first frame, which comes with the next pass of the event loop.
        ``CaptureRefused`` when no picture can be taken now; ``VideoError`` when the writer
        cannot start: nothing moved then."""
        blocker = self.capture_blocker()
        if blocker is not None:
            raise CaptureRefused(blocker)
        host, clock, look = self._get_host(), self._get_clock(), self._get_look()
        gpu, commit, pooled = _headrooms(host)
        if not _need_fits(size, gpu=gpu, commit=commit, pooled=pooled):
            raise CaptureRefused("memory")   # #809: a tour's frames hold the size's targets
        from .tour_recorder import TourRecorder

        self._tour_size = size
        # #734: a held camera's frames (a time-lapse) fit the shadow map like a picture; a
        # moving camera's keep the view's stable fit — a fitted map would crawl with it
        self._tour_still = isinstance(spec.motion, HeldCamera)
        recorder = TourRecorder(spec, writer, self._tour_frame, self._tour_clock,
                                self._tour_settled, realtime=realtime,
                                view_showing=self._is_pane_showing, parent=self)
        recorder.start()   # raises before anything moved
        host.begin_captures()
        # every frame of a recording shows the plan date's lawns: no hold (SEASON PLAYBACK);
        # and its plants grow to every frame's date at once: the recorder moves the date only
        # after the last frame was taken, so no interval paces it (#804)
        controller = self._get_controller()
        if controller is not None:
            controller.hold_season = False
            controller.pace_regrowth = False
        self.clock_wanted.emit()
        # ONE hold, and only a tour that moves the clock takes it (issue #730). A tour
        # with no date and no time range is a flight: it never writes the clock, so it
        # must never put a snapshot back over a change the owner made meanwhile.
        self._clock_hold = None
        self._tour_utc_time = None
        self._tour_holds_utc = spec.date_range is not None and spec.time_range is None
        self._tour_date_range = spec.date_range
        self._cancel_pending_flight_end()
        if spec.date_range is not None or spec.time_range is not None:
            self._clock_hold = clock.wall if clock is not None else None
        if look is not None:
            look.hold_preset(True)   # a recording view presents little: not a slow machine
        recorder.finished.connect(self._on_tour_finished)
        recorder.progress.connect(self._on_tour_progress)
        recorder.paused_changed.connect(self._on_tour_paused)
        recorder.finishing.connect(self._on_tour_finishing)
        self._recorder = recorder
        self._recording_file = not realtime
        self._tour_progress = (0, int(recorder.total))
        self._tour_paused = False
        self._tour_finishing = False
        self._last_tour = None
        self.tour_state_changed.emit()
        if not realtime:   # a preview shows how the tour moves, and does not wait for leaves
            self._fly_path(path_eyes(spec), self._flight_heights(spec))
        return recorder

    def _on_tour_progress(self, done: int, total: int, _image: object) -> None:
        self._tour_progress = (int(done), int(total))
        self.tour_state_changed.emit()

    def _on_tour_paused(self, paused: bool) -> None:
        self._tour_paused = bool(paused)
        self.tour_state_changed.emit()

    def _on_tour_finishing(self) -> None:
        self._tour_finishing = True
        self.tour_state_changed.emit()

    def _tour_frame(self, frame: TourFrame) -> QImage:
        """A tour's picture of one frame: from the frame's camera, on the frame's wind."""
        from .quick3d.shots import PerspectiveShot

        key = frame.key
        self._aim_lamps(key.target)   # its lamps, not the view's (#687)
        image: QImage = self._get_host().capture(
            self._tour_size, PerspectiveShot(key.eye, key.target, key.fov_deg),
            wind_time_s=frame.wind_time_s, label=f"tour{frame.index}",
            fitted_shadows=self._tour_still)
        return image

    def _tour_clock(self, day: date | None, moment: day_time | None) -> None:
        """Move the clock for one frame.

        A tour that sweeps the year holds the UTC time, not the wall time (issue #732).
        The sun is computed from ``SimClock.utc``: holding the wall time across a DST
        change moves the sun by an hour, which read as a 24-level brightness step in the
        video. The wall reading is still what is written (ADR-053: user-facing writers
        hand wall readings); it is derived through the zone from the held UTC instant by
        ``SimClock.set_utc_time_on``, so the repeated autumn hour's ``fold`` is right; a
        local date with no exact instant gets the nearest reading on that date, at most a
        minute away, so the date range the dialog promised holds."""
        clock = self._get_clock()
        if clock is None:
            return
        if day is not None:
            clock.set_date(day)
            if self._tour_holds_utc:
                if self._tour_utc_time is None:
                    # The first frame shows the date the dialog says at the time the owner's
                    # clock had; THAT instant is what the rest of the year holds.
                    self._tour_utc_time = clock.utc.time()
                else:
                    clock.set_utc_time_on(day, self._tour_utc_time)
        if moment is not None:
            clock.set_time_of_day(moment)

    def _tour_settled(self) -> bool:
        """Everything that follows from the frame's date and time has happened."""
        controller = self._get_controller()
        if controller is None:
            return True
        if not controller.idle or controller.capturing or self._forge_pending() > 0:
            return False
        look = self._get_look()
        if look is not None:
            look.settle_sky()   # the sky of this very moment, not of when the sun rests
        return True

    def cancel_recording(self) -> bool:
        """Cancel the run in progress. False when there is none, or when its last frame is
        out and the file is closing (too late, #835)."""
        if self._recorder is not None:
            return bool(self._recorder.cancel())
        return False

    def _on_tour_finished(self, result: TourResult) -> None:
        recorder, self._recorder = self._recorder, None
        self._recording_file = False
        self._tour_progress = None
        self._tour_paused = False
        self._tour_finishing = False
        self._last_tour = (bool(result.ok), bool(result.cancelled), int(result.frames),
                           int(result.unsettled), result.reason or "write_failed")
        if recorder is not None:
            recorder.deleteLater()
        moment = self._clock_hold
        date_tour = self._tour_date_range is not None
        self._tour_date_range = None
        self._tour_utc_time = None
        self._tour_holds_utc = False
        controller = self._get_controller()
        if controller is not None:
            controller.hold_season = True
            controller.pace_regrowth = True
        try:
            try:
                self._aim_lamps(None)   # the view's own lamps again (#687)
                host = self._get_host()
                if host is not None:
                    host.end_captures()   # its render targets go; a 4K tour holds about 600 MB
            except Exception as error:  # noqa: BLE001 - a dead engine must not keep the owner's clock
                _LOG.error("Camera tour: could not let go of the engine (%s: %s)",
                           type(error).__name__, log_text(error))
            clock = self._get_clock()
            if clock is not None and moment is not None:
                clock.set_datetime(moment)   # the owner's date and time, as they were
        except Exception as error:  # noqa: BLE001 - one listener must not skip the rest
            _LOG.error("Camera tour: could not put the clock back (%s: %s)",
                       type(error).__name__, log_text(error))
        finally:
            self._clock_hold = None   # only after the clock is the owner's again
            look = self._get_look()
            if look is not None:
                look.hold_preset(False)
        if date_tour:
            self._end_flight_after_restore()
        else:
            self._fly_path(None)
        _LOG.info("Camera tour: ok=%s cancelled=%s frames=%d unsettled=%d", result.ok,
                  result.cancelled, result.frames, result.unsettled)
        self.tour_state_changed.emit()

    def _disconnect_flight_check(self) -> None:
        check, self._flight_end_check = self._flight_end_check, None
        failed, self._flight_failed_check = self._flight_failed_check, None
        controller = self._get_controller()
        if controller is None:
            return
        if check is not None:
            with contextlib.suppress(TypeError, RuntimeError):
                controller.applied.disconnect(check)
        if failed is not None:
            with contextlib.suppress(TypeError, RuntimeError):
                controller.failed.disconnect(failed)

    def _cancel_pending_flight_end(self) -> None:
        """Drop a restore waiter from an earlier tour (a new run owns the flight now)."""
        self._disconnect_flight_check()
        self._flight_end_token = None

    def _end_flight_after_restore(self) -> None:
        """End a date tour's flight only after the restored-date scene pass is applied.

        The tour's grown dates must never write the owner's live LOD memory; keeping the
        flight (whose snapshots are read-only for that memory) active until the restored
        pass is admitted makes the ordered cleanup unnecessary (#1225 review round 9)."""
        from PyQt6.QtCore import QTimer

        controller, clock = self._get_controller(), self._get_clock()
        if controller is None or clock is None:
            self._fly_path(None)
            return
        self._cancel_pending_flight_end()
        token = object()
        self._flight_end_token = token

        def finish(_report: Any = None) -> None:
            if self._flight_end_token is not token:
                return
            self._disconnect_flight_check()
            # after this pass's own slots (the forge's snapshot is admitted first)
            QTimer.singleShot(0, lambda: self._finish_flight_now(token))

        def current_date() -> Any:
            now = self._get_clock()
            return None if now is None else now.plan_date

        def restored_snapshot_current() -> bool:
            now = self._get_clock()
            if now is None:
                return True
            last = getattr(controller, "last_snapshot_tick", None)
            if last is None or getattr(last, "pass_date", None) != now.plan_date:
                return False
            return int(getattr(last, "serial", 0)) >= int(controller.snapshot_serial)

        def finish_if_current(report: Any = None) -> None:
            target = current_date()
            if target is None:
                finish()
                return
            if report is not None:
                if not getattr(report, "snapshot", False):
                    return
                if getattr(report, "pass_date", None) != target:
                    return
                if getattr(report, "serial", 0) < controller.snapshot_serial:
                    return  # a newer read is on its way; wait for its report
            elif not restored_snapshot_current():
                return
            finish()

        self._flight_end_check = finish_if_current
        controller.applied.connect(finish_if_current)

        def failed_check(_message: str) -> None:
            # a newer read that never applies (a failed read) must not keep the flight
            # active when the installed snapshot is already the owner's date
            now = current_date()
            last = getattr(controller, "last_snapshot_tick", None)
            if now is not None and last is not None and getattr(last, "pass_date", None) == now:
                finish()

        self._flight_failed_check = failed_check
        controller.failed.connect(failed_check)
        QTimer.singleShot(0, finish_if_current)

    def _finish_flight_now(self, token: object) -> None:
        if self._flight_end_token is not token:
            return
        controller, clock = self._get_controller(), self._get_clock()
        last = getattr(controller, "last_snapshot_tick", None) if controller is not None else None
        if controller is not None and clock is not None:
            current = (
                last is not None
                and getattr(last, "pass_date", None) == clock.plan_date
                and getattr(last, "serial", 0) >= controller.snapshot_serial
            )
            if not current:
                # a newer read/ticket can still apply: keep the flight and wait for it
                self._end_flight_after_restore()
                return
        self._flight_end_token = None
        self._disconnect_flight_check()
        self._fly_path(None)

    def shutdown(self, timeout_s: float = 2.5) -> None:
        """The window is closing: end a recording and wait for its file to close.

        ``closeEvent`` runs while Qt's event loop can still deliver the writer's finish,
        so a bounded nested loop here is what turns "the app went away" into a closed
        file instead of a ``.part.mp4`` left beside the user's video (issue #731). If the
        encoder does not close in time, the path is reported: the file may stay, and the
        user is told where."""
        self._cancel_pending_flight_end()
        recorder = self._recorder
        if recorder is None:
            return
        from PyQt6.QtCore import QEventLoop, QTimer

        # A modal dialog would sit in front of the close and could not be answered.
        dialog, self._dialog = self._dialog, None
        self._dialog_closing = None
        if dialog is not None:
            dialog.close_for_shutdown()
            dialog.hide()   # a visible modal dialog would sit under the warning below
        recorder.abort_now()
        if self._recorder is None:   # a preview's writer finished synchronously
            return
        loop = QEventLoop()
        recorder.finished.connect(lambda _result: loop.quit())
        limit = QTimer(loop)
        limit.setSingleShot(True)
        limit.timeout.connect(loop.quit)
        limit.start(max(1, int(timeout_s * 1000.0)))
        loop.exec()
        if self._recorder is not None:
            path = recorder.output_path()
            target = recorder.delivery_target()
            if target is not None:
                _LOG.warning("Camera tour: delivery continues after window close; destination %s, "
                             "retained render on failure %s", target, path)
                QMessageBox.warning(
                    self._parent, _tr("Camera Tour"),
                    _tr("Video delivery is still finishing. Its destination is {path}; "
                        "if it cannot be delivered, the render is kept as {part}. "
                        "Check the application log for the result.").format(path=target, part=path))
                return
            _LOG.warning("Camera tour: the file had not closed when the window went; "
                         "its unfinished output may stay at %s", path)
            QMessageBox.warning(
                self._parent, _tr("Camera Tour"),
                _tr("The recording could not be closed before the window went. "
                    "Its unfinished output may stay at {path}.").format(path=path))

    # ── pictures for an agent ────────────────────────────────────────────────

    def capture_blocker(self, *, for_agent: bool = False) -> str | None:
        """Why no picture can be taken now — a key of ``BLOCKERS`` — or None. Never waits:
        it is what stands between an agent and a timeout. ``for_agent`` (#736): the
        pipeline may run unseen for an agent (``serve_agent``), so a view that is not
        shown is only "warming up" while that engine builds, never "not open"."""
        state = self._view_state()
        if state in ("unavailable", "failed"):
            return "unavailable"
        host = self._get_host()
        if for_agent and self._agent_served:
            if host is None or state == "not_started":
                return "warming_up"
        elif host is None or state == "not_started" or not self._is_pane_showing():
            return "not_open"
        if self._recorder is not None:
            return "recording"
        controller = self._get_controller()
        if (state != "running" or controller is None or not controller.idle
                or controller.capturing or self._forge_pending() > 0):
            return "warming_up"
        return None

    def agent_picture(self, size: tuple[int, int], shot: Any = None) -> dict[str, Any]:
        """A picture for an agent, as PNG bytes and what it shows (``render_3d_view``). The
        view's look without photo mode's development: an agent asks what the plan looks like.
        ``CaptureRefused`` instead of a timeout. Reads, and changes nothing the owner sees.

        #736 (ADR-034 addendum): while only the plan is shown the picture is rendered by an
        engine that runs UNSEEN (``Workspace.serve_agent``): the first call starts it and is
        refused "warming up" until it is built; it stays warm for two minutes after the
        last picture. The plants near the agent's camera may gain detail for it, none is
        made coarser (``ForgeWorker.agent_eyes``): until they have, it is "warming up" too.
        The owner's mode, tab, camera and date never change."""
        from .quick3d.lifecycle import CaptureIncomplete, HostStateError

        if self._recorder is not None:   # before anything is started for the agent
            raise CaptureRefused("recording")
        refusal = self._serve_agent()
        self._agent_served = refusal is None
        if refusal is not None:   # said as it is: "unavailable" is not "not open"
            raise CaptureRefused(refusal)
        if shot is None:   # the owner's view; before the owner framed this document in
            shot = self._agent_default_shot(size)   # 3D, the view 3D would open on
        # the picture's camera gets its own plant detail, upgrade only
        self._agent_eyes(None if shot is None else [tuple(shot.eye)])
        try:
            blocker = self.capture_blocker(for_agent=True)
            if blocker is not None:
                raise CaptureRefused(blocker)
            host = self._get_host()
            gpu, commit, pooled = _headrooms(host)
            if not _need_fits(size, gpu=gpu, commit=commit, pooled=pooled):
                raise CaptureRefused("memory")   # #809: never ask Qt for what it cannot hold
        except CaptureRefused as refused:
            # only "warming up" waits for the eyes' detail; any other refusal gives it
            # back, so nothing changes for the owner's view ("Nothing was changed")
            if refused.code != "warming_up":
                self._agent_eyes(None)
                self._agent_pictured()   # #1271: a warm handover's notice does not stay
            raise
        if shot is not None:
            self._aim_lamps(shot.target)   # its own lamps, not the view's (#687)
        try:
            image = host.capture(size, shot, photo=NO_PHOTO, label="agent",
                                 fitted_shadows=True)   # a still picture (#734)
        except HostStateError as error:   # resized or hidden a moment ago: "not now"
            _LOG.info("render_3d_view: no frame right now (%s)", log_text(error))
            raise CaptureRefused("warming_up") from error
        except CaptureIncomplete as error:   # #809: a lost device is an error, not a picture
            _LOG.warning("render_3d_view: incomplete picture refused (%s)", log_text(error))
            self._agent_eyes(None)
            self._agent_pictured()   # #1271: a warm handover's notice does not stay
            raise CaptureRefused("device_lost") from error
        except Exception:   # any other failure gives the detail back too (senior review 2)
            self._agent_eyes(None)
            self._agent_pictured()   # #1271: a warm handover's notice does not stay
            raise
        finally:
            if shot is not None:
                self._aim_lamps(None)
        self._agent_eyes(None)   # the picture is taken: the normal LOD pass tidies up
        self._agent_pictured()
        buffer = QBuffer()
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        image.save(buffer, "PNG")
        png = bytes(buffer.data())
        buffer.close()
        eye, target, fov = (shot.eye, shot.target, shot.fov_deg) if shot is not None else \
            self._get_camera_now()
        clock, controller, look = self._get_clock(), self._get_controller(), self._get_look()
        sun = controller.sync.sun if controller is not None else None
        return {
            "png_bytes": png,
            "image_width_px": image.width(),
            "image_height_px": image.height(),
            "eye": _point(eye),
            "target": _point(target),
            "fov_deg": float(fov),
            "plan_date": clock.plan_date.isoformat() if clock is not None else None,
            "time_of_day": clock.time_of_day.isoformat("minutes") if clock is not None else None,
            "sun_elevation_deg": float(sun.elevation_deg) if sun is not None else None,
            "sun_azimuth_deg": float(sun.azimuth_deg) if sun is not None else None,
            "weather": look.weather if look is not None else None,
            "quality_preset": look.preset if look is not None else None,
            "roofs_hidden": bool(host.scene_property("roofsHidden")),
            "overlays": [layer for layer, prop in (("shade", "shadeVisible"), ("drape", "drapeVisible"),
                                                   ("lines", "linesVisible"))
                         if host.scene_property(prop)],
        }
