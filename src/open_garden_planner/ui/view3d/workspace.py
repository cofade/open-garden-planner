"""The Plan / 3D / Split workspace of the main window (Phase 17 L1.3, ADR-060).

The area that held the canvas view holds a ``Workspace``: the canvas, and — once
the user first asks for it — a 3D pane beside it. Three modes:

- **Plan**: the canvas alone. Its size and its pixels are what they were without
  the workspace; the only addition on screen is a small floating mode switch.
- **3D**: the 3D pane alone.
- **Split**: canvas | 3D pane in a splitter. Neither side collapses: a collapsed
  3D pane would be a third way of saying "Plan" in which the engine keeps running.

Nothing of the 3D engine is imported or created before the first switch to 3D or
Split; after that ONE engine host is kept for the life of the window and only
hidden and shown. This module imports no Qt Quick binding at all: the engine is
built by ``engine_factory`` — by default ``ui/view3d/quick3d`` — which is also the
seam the tests put a recording sink into.

Layout rule (ADR-060): the 3D view is a NATIVE window inside a container, and no
sibling widget paints over it. So nothing here ever overlays it — every control,
notice and message of the 3D pane sits in a strip ABOVE the view, or replaces it.
L1.8's info card goes into the same pane, beside or below the view, not on top.

What moves the camera: user input (``OrbitInput``), "Reset 3D view", the first
open, and a document change — the four calls in ``_on_document_shown``,
``reset_view`` and the input filter. No edit does.

Selection, the info card and walk mode (L1.8) are the class's last section. There is
ONE selection — the canvas scene's: a click in the 3D view becomes a canvas
selection by the canvas's own rules, the canvas's selection becomes the ring in 3D
and the card BELOW the view. Walk mode is a second source for ``_apply_camera``
(the walker's eye instead of the orbit pose) and touches nothing else — not the
orbit camera, not the plan, not the undo stack.

Timers: the pipeline's tick is ``Scene3DController``'s; this module adds three, and
all stop when the 3D pane is hidden — the camera step (runs only while the camera
is still moving), the health poll (``Quick3DHost.health()``: first frame,
graphics failure, QML warnings — never a Qt message handler, which deadlocks
beside Qt's render thread) and the build notice's fallback (below).

THE FIRST PASS OF A DOCUMENT WAITS FOR ITS NOTICE. A first pass costs the sum of
its items — milliseconds for a garden, seconds for a hostile plan — with the GUI
thread inside it. So "Building the 3D view…" is set, and the pipeline is started
by THE PAINT of that label (``_announce_build`` / ``eventFilter``), not by a timer
that hopes the paint came first; a label that is never painted releases the
pipeline after ``BUILD_NOTICE_WAIT_MS``. The same for a new document while 3D is
shown.

NOTHING HERE TAKES A FRAME FROM THE LIVE VIEW (ADR-060 decision 17, measured). A
readback of the host (``grab()``, and ``wait_ready()`` / ``pick()`` / ``project()``,
which need a frame) renders a frame of its own that is never presented, and what
such a frame holds is given back only when a PRESENTED frame ends — in a view that
presents nothing (the display asleep), never. So the pass, the health poll, the
timers, a resize and the splitter ask the host for none of them: the workspace
tells the engine what the plan is, and Qt draws it when it draws. A picture of the
3D view for a file or a thumbnail goes through ``quick3d/offscreen.py`` (a host of
its own that gives everything back when it closes), never through the shown host.
A click that picks (L1.8) is a user's own action, once — and it is made in
``orbit_input.py``, nowhere else. A photo, a tour's frames and an agent's picture (L6)
are someone's own action too, and they are made in ``workspace_capture.py``, nowhere else:
through the scene's second View3D, which moves nothing on screen (ADR-072). Pinned by a
scan of this package's modules and by a stand-in host that records such calls.

WHAT A DESTROYED MODEL LEAVES BEHIND (ADR-060, measured). Qt Quick 3D keeps
graphics state for every Model it once drew — about 0.2 MB each on Direct3D 11
with the sun's shadow passes — until ``QQuickWindow.releaseResources()`` is
called; nothing else gives it back (20 rebuilds of the small bench plan in a
presenting view, no readback: 19 MB per rebuild without, 2 with). The sink says
how many items really lost a Model (``Quick3DSink.items_retired``, #531: a regrowth
that reloads its Models in place loses none; a sink without the count falls back on
the passes' ``TickReport.retired``); the workspace counts them and tells the
host to let go — when the pipeline has been quiet for a moment
(``RELEASE_AFTER_RETIRED``), or at once when a flood of them piles up
(``RELEASE_NOW_RETIRED``: an animated date regrows every dated plant per tick).
"""

from __future__ import annotations

import contextlib
import enum
import logging
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Final

from PyQt6.QtCore import QEvent, QObject, QPoint, QRect, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import (
    QAction,
    QActionGroup,
    QHideEvent,
    QKeySequence,
    QShowEvent,
)
from PyQt6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLayout,
    QLayoutItem,
    QMenu,
    QPushButton,
    QSizePolicy,
    QSplitter,
    QStackedWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from open_garden_planner.core.measurement_display import length_text
from open_garden_planner.core.phenology import plan_latitude, seasonal_ground_tint
from open_garden_planner.core.plain_text import clip_text, log_text
from open_garden_planner.core.scene3d.camera import FOV_DEG, OrbitCamera
from open_garden_planner.ui.operations.binding import bind_action, bind_signal, declare_key
from open_garden_planner.ui.sim_clock_subscription import connect_qobject
from open_garden_planner.ui.units_notifier import units_notifier

from .analysis_modes import DrapeMode
from .init_guard import Init3DGuard, ModeReason, RenderMode, default_directory
from .workspace_analysis import XRAY_DELAY_MS as XRAY_DELAY_MS
from .workspace_analysis import WorkspaceAnalysisCoordinator
from .workspace_capture import WorkspaceCaptureCoordinator
from .workspace_legend import (
    SunPathLegend,
)
from .workspace_living import WorkspaceLivingCoordinator
from .workspace_protocols import (
    EngineHost,
    EngineSink,
    HeatmapSource,
    ShadowsSource,
    SunHoursSource,
)
from .workspace_recording import RecordingNotice
from .workspace_selection import WorkspaceSelectionCoordinator
from .workspace_walk import WorkspaceWalkCoordinator
from .workspace_wipe import WorkspaceWipeCoordinator

if TYPE_CHECKING:
    from PyQt6.QtWidgets import QGraphicsScene

    from open_garden_planner.core.sim_clock import SimClock

    from .analysis_controller import AnalysisController
    from .forge_worker import ForgeWorker
    from .growth_jump import GrowthJump
    from .info_card import CardSubject, View3DCardSlot, View3DInfoCard
    from .look_controller import LookController
    from .orbit_input import OrbitInput
    from .problems_dialog import View3DProblemsDialog
    from .sync_controller import Scene3DController, TickReport

_LOG: Final = logging.getLogger(__name__)

#: The 3D pane never gets narrower than this in Split mode (it does not collapse).
MIN_PANE_WIDTH: Final = 220
#: The camera is stepped at this interval while it moves.
CAMERA_STEP_MS: Final = 16
#: How long the live 3D camera must rest before fitting its shadow map to the casters
#: (#894): while moving, the view keeps the stable texel-locked map so shadow edges do not
#: crawl; once resting, it switches to the sharper fitted map so preview matches saved photo.
SHADOW_FIT_DELAY_MS: Final = 250
#: The health poll: fast until the first frame was presented, then slow.
HEALTH_FAST_MS: Final = 200
HEALTH_SLOW_MS: Final = 2000
#: How long the first pass of a document waits for its notice to be painted before it
#: starts anyway (a label that some platform never paints must not hold 3D back).
BUILD_NOTICE_WAIT_MS: Final = 250
#: The engine's cached graphics state is released once this many items lost their
#: Models AND the pipeline has been quiet for ``RELEASE_IDLE_S`` (the health poll
#: looks) — at about 0.2 MB per Model that is some 13 MB.
RELEASE_AFTER_RETIRED: Final = 64
RELEASE_IDLE_S: Final = 0.5
#: … and at once, with the pass, when this many piled up: a pipeline that is never
#: quiet (an animated date) must not keep hundreds of megabytes waiting for quiet.
#: One release costs 2 to 10 ms and the next frame as much again (measured).
RELEASE_NOW_RETIRED: Final = 512
#: Cutaway's X-ray (L2.4) is recomputed this long after the camera, the selection or
#: the records last changed — never per frame of a moving camera (a few to tens of ms
#: of ray tests on the GUI thread).
#: Where the floating mode switch sits over the canvas: clear of the rulers' corner.
_FLOAT_OFFSET: Final = 28
_SPLITTER_KEY: Final = "workspace"
#: The status line's notices, most pressing first. One is shown at a time, and each
#: stays until what it says is over: "building" and "the update failed" until a pass
#: went through, "the engine reported a problem" until that engine is gone.
_NOTICE_BUILDING: Final = "building"
_NOTICE_SYNC: Final = "sync"
_NOTICE_ENGINE: Final = "engine"
#: A whole-plan read that outlasts ``BUILD_NOTICE_WAIT_MS`` (#452): the plan in 3D is
#: a moment behind the canvas while the read runs. Least pressing — the first frame,
#: a failed update and the engine's own trouble are said first.
_NOTICE_UPDATING: Final = "updating"
_NOTICE_ORDER: Final = (_NOTICE_BUILDING, _NOTICE_SYNC, _NOTICE_ENGINE, _NOTICE_UPDATING)
#: #736 (ADR-034 addendum): an engine started for an agent while only the plan is shown
#: stays this long after the agent's last picture, then it is torn down, so that it does
#: not hold graphics memory for the rest of the session.
AGENT_WARM_MS: Final = 120_000
#: The problems list shows at most this many rows (and says how many more there are):
#: a plan can refuse thousands of items — a duplicated id is a reason — and the list
#: is filled on the GUI thread, again whenever the problems change while it is open.
MAX_PROBLEM_ROWS: Final = 200


class WorkspaceMode(enum.Enum):
    PLAN = "plan"
    VIEW3D = "3d"
    SPLIT = "split"


class View3DState(enum.Enum):
    """Where the 3D pane is in its life."""

    NOT_STARTED = "not_started"   # 3D was never asked for (nothing was imported)
    STARTING = "starting"         # the engine is built; no frame was presented yet
    RUNNING = "running"
    UNAVAILABLE = "unavailable"   # Qt could not create the graphics device
    FAILED = "failed"             # building the engine raised (an import, the scene file)


def _now() -> float:
    """The clock "quiet for a moment" is measured on (the tests hold it)."""
    return time.monotonic()


# EngineHost imported from .workspace_protocols


#: ``factory(prefer_software) -> (host, sink)`` — builds the engine. THE TEST SEAM.
EngineFactory = Callable[[bool], "tuple[EngineHost, EngineSink]"]
LocationProvider = Callable[[], "Mapping[str, Any] | None"]


def _platform_draws_no_window() -> bool:
    """Qt runs on a platform that shows no window (``offscreen``, ``minimal``): an unseen
    engine for an agent would draw nothing there (#736)."""
    from PyQt6.QtGui import QGuiApplication

    return QGuiApplication.platformName() in ("offscreen", "minimal")


def _log_failure(what: str, error: BaseException) -> None:
    """ONE line at ERROR — what failed, the exception's type and its message, the
    message normalised and capped — and the traceback at DEBUG only: a traceback's
    last line is the raw message, and ``app.log`` is a file a user sends to
    support (``core/plain_text.py``, §8.11)."""
    _LOG.error("%s (%s: %s)", what, log_text(type(error).__name__), log_text(error))
    _LOG.debug("%s - traceback", what, exc_info=error)


def _command_button(text: str, parent: QWidget) -> QToolButton:
    """A button of the 3D pane's strip: a short command, flat, and never narrower than
    its text (a button cannot wrap; squeezed, it cuts its text with no ellipsis)."""
    button = QToolButton(parent)
    button.setText(text)
    button.setAutoRaise(True)
    button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    button.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
    return button


def quick3d_engine(prefer_software: bool) -> tuple[EngineHost, EngineSink]:
    """The production engine: a ``Quick3DHost`` and the ``Quick3DSink`` that drives
    it. Importing the two modules here is what loads Qt Quick 3D — on first use."""
    from .quick3d.adapter import Quick3DSink
    from .quick3d.host import Quick3DHost

    host = Quick3DHost(prefer_software=prefer_software)
    return host, Quick3DSink(host)


class ModeSwitch(QFrame):
    """The segmented control: three buttons that ARE the three mode actions."""

    def __init__(self, actions: list[QAction], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.setAutoFillBackground(True)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(2, 2, 2, 2)
        layout.setSpacing(0)
        self.buttons: list[QToolButton] = []
        for action in actions:
            button = QToolButton(self)
            button.setDefaultAction(action)
            button.setAutoRaise(True)
            button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            layout.addWidget(button)
            self.buttons.append(button)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.adjustSize()


class _WrapRow(QLayout):
    """The strip's row of controls: left to right, and onto a second line only when the
    pane is too narrow for one (L2). In German a Split pane of a 1366 px window had 7 px
    left beside "Reset 3D View" and "Walk" — L2's Analyze button would have cut the
    notices below (the test of every notice in a 1366 px window found it; the eye-height
    box of L1.8 had once done the same). A wrapping row asks for the widest control's
    width, never for the sum: no control is ever narrower than its text, and the pane
    is never wider than the window gives it."""

    def __init__(self, parent: QWidget | None = None, spacing: int = 6) -> None:
        super().__init__(parent)
        self._items: list[QLayoutItem] = []
        self.setContentsMargins(0, 0, 0, 0)
        self.setSpacing(spacing)

    def addItem(self, item: QLayoutItem | None) -> None:  # noqa: N802 - Qt's name
        if item is not None:
            self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int) -> QLayoutItem | None:  # noqa: N802 - Qt's name
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index: int) -> QLayoutItem | None:  # noqa: N802 - Qt's name
        return self._items.pop(index) if 0 <= index < len(self._items) else None

    def expandingDirections(self) -> Qt.Orientation:  # noqa: N802 - Qt's name
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:  # noqa: N802 - Qt's name
        return True

    def heightForWidth(self, width: int) -> int:  # noqa: N802 - Qt's name
        return self._arrange(QRect(0, 0, width, 0), apply=False)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt's name
        shown = [item.sizeHint() for item in self._items if not item.isEmpty()]
        width = sum(size.width() for size in shown) + self.spacing() * max(len(shown) - 1, 0)
        return QSize(width, max((size.height() for size in shown), default=0))

    def minimumSize(self) -> QSize:  # noqa: N802 - Qt's name
        shown = [item.sizeHint() for item in self._items if not item.isEmpty()]
        return QSize(max((size.width() for size in shown), default=0),
                     max((size.height() for size in shown), default=0))

    def setGeometry(self, rect: QRect) -> None:  # noqa: N802 - Qt's name
        super().setGeometry(rect)
        self._arrange(rect, apply=True)

    def _arrange(self, rect: QRect, *, apply: bool) -> int:
        x, y, line = rect.x(), rect.y(), 0
        for item in self._items:
            if item.isEmpty():
                continue
            size = item.sizeHint()
            if x > rect.x() and x + size.width() > rect.x() + rect.width():
                x, y, line = rect.x(), y + line + self.spacing(), 0
            if apply:
                item.setGeometry(QRect(QPoint(x, y), size))
            x += size.width() + self.spacing()
            line = max(line, size.height())
        return y + line - rect.y()


@dataclass(frozen=True)
class _OwnerStateCarrier:
    """One piece of the owner's 3D view state carried across an engine swap (#736, #1271):
    the keys it reads and writes, whether it is restored as soon as the owner's engine is
    up (``now``) or after the document reached it (``document``), the ``Workspace``
    methods that read, restore and neutralise it, and the method naming the checkable
    view action(s) it governs (the drift guard). The carry set is data-driven: a new
    carried state adds one row here and can no longer be forgotten by the restore or
    neutralise side."""

    keys: tuple[str, ...]
    when: str
    read: str
    restore: str
    neutralise: str
    actions: str


_OWNER_STATE_CARRIERS: Final = (
    _OwnerStateCarrier(("photo",), "now", "_read_photo_carried", "_restore_photo_carried",
                       "_neutralise_photo_carried", "_carried_photo_actions"),
    _OwnerStateCarrier(("walking", "walk_state"), "document", "_read_walk_carried",
                       "_restore_walk_carried", "_neutralise_walk_carried",
                       "_carried_walk_actions"),
    _OwnerStateCarrier(("drape",), "now", "_read_drape_carried", "_restore_drape_carried",
                       "_neutralise_drape_carried", "_carried_drape_actions"),
    _OwnerStateCarrier(("sun_path",), "now", "_read_sun_path_carried",
                       "_restore_sun_path_carried", "_neutralise_sun_path_carried",
                       "_carried_sun_path_actions"),
    _OwnerStateCarrier(("cutaway",), "now", "_read_cutaway_carried",
                       "_restore_cutaway_carried", "_neutralise_cutaway_carried",
                       "_carried_cutaway_actions"),
)


class _Pane3D(QWidget):
    """The 3D side: a strip of controls and notices above the view — or, when there
    is no view, a message in its place. Says when it is shown and hidden.

    The strip has TWO parts, one above the other: a row of controls
    (``strip_layout`` — the mode switch, "Reset 3D View") and, below it, the notices
    (``notice_layout``), one per line. One row for all of it needed 785 px, and in
    Split a 1366 px window gives the pane 455: the last sentence was cut, with no
    ellipsis and no tooltip. So every SENTENCE is a label that wraps its words, and a
    BUTTON holds a short command, is never narrower than its text and, where it
    follows a sentence, has a row of its own (a button cannot wrap: the German
    "try hardware" button alone needed 456 px of text). ``notices`` is hidden while
    it has nothing to say, so the strip is one row high on a healthy machine."""

    showing_changed = pyqtSignal(bool)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumWidth(MIN_PANE_WIDTH)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self.strip = QWidget(self)
        rows = QVBoxLayout(self.strip)
        rows.setContentsMargins(4, 2, 4, 2)
        rows.setSpacing(2)
        controls = QWidget(self.strip)
        self.strip_layout = _WrapRow(controls)  # wraps only in a narrow pane (L2)
        rows.addWidget(controls)
        self.notices = QWidget(self.strip)
        self.notice_layout = QVBoxLayout(self.notices)
        self.notice_layout.setContentsMargins(0, 0, 0, 0)
        self.notice_layout.setSpacing(2)
        rows.addWidget(self.notices)
        self.notices.hide()
        outer.addWidget(self.strip)
        self.body = QStackedWidget(self)
        outer.addWidget(self.body, 1)
        # page 0: a message instead of a view (nothing built yet, or it could not be)
        self.message_page = QWidget(self.body)
        message_layout = QVBoxLayout(self.message_page)
        message_layout.addStretch(1)
        self.message_label = QLabel("", self.message_page)
        # PLAIN text, said out loud: this label shows an exception's message, and a
        # QLabel left on AutoText would render markup found in it (§8.11)
        self.message_label.setTextFormat(Qt.TextFormat.PlainText)
        self.message_label.setWordWrap(True)
        self.message_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.message_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        message_layout.addWidget(self.message_label)
        self.message_button = QPushButton("", self.message_page)
        self.message_button.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        message_layout.addWidget(self.message_button, 0, Qt.AlignmentFlag.AlignHCenter)
        message_layout.addStretch(1)
        self.body.addWidget(self.message_page)
        self.engine_widget: QWidget | None = None

    def show_engine(self, widget: QWidget) -> None:
        self.engine_widget = widget
        self.body.addWidget(widget)
        self.body.setCurrentWidget(widget)

    def show_message(self, text: str, button_text: str = "") -> None:
        self.message_label.setText(text)
        self.message_button.setText(button_text)
        self.message_button.setVisible(bool(button_text))
        self.message_button.setEnabled(True)
        self.body.setCurrentWidget(self.message_page)

    def drop_engine(self) -> None:
        widget, self.engine_widget = self.engine_widget, None
        if widget is not None:
            self.body.removeWidget(widget)

    def showEvent(self, event: QShowEvent | None) -> None:  # noqa: N802 - Qt's name
        super().showEvent(event)
        self.showing_changed.emit(True)

    def hideEvent(self, event: QHideEvent | None) -> None:  # noqa: N802 - Qt's name
        super().hideEvent(event)
        self.showing_changed.emit(False)


class Workspace(QWidget):
    """The workspace widget (module docstring). One per main window."""

    mode_changed = pyqtSignal(object)
    ground_context_requested = pyqtSignal(QPoint)
    #: The 3D pane's state changed (``View3DState``).
    view3d_state_changed = pyqtSignal(object)
    #: L5.3: Today's Weather needs the forecast (the app fetches it through the
    #: Planting Calendar's weather widget and answers with ``set_weather_forecast``).
    forecast_wanted = pyqtSignal()
    #: #736: what the owner is told while an agent's unseen engine starts and builds -
    #: the 2D window may be held meanwhile - and "" once it is ready (the window shows
    #: it in its status bar, painted before the work starts).
    agent_notice = pyqtSignal(str)
    #: #835 review: what the owner is told in the window's status bar about a camera tour
    #: that records a file - it waits while the 3D view is hidden, or a control was
    #: refused because of it - and "" once that is over (the window clears its own line).
    recording_status = pyqtSignal(str)
    #: A growth jump is about to move the plan date (#824/#835 review r6): the window stops
    #: the sun toolbar's year animation, whose next tick would otherwise end the jump.
    date_wanted = pyqtSignal()

    def __init__(self, canvas_view: QWidget, *, engine_factory: EngineFactory | None = None,
                 guard: Init3DGuard | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        units_notifier().changed.connect(self._on_units_changed)
        self._canvas = canvas_view
        #: THE TEST SEAM: what builds the engine on first use. Replace it BEFORE the
        #: first switch to 3D / Split (``(host, sink) = factory(prefer_software)``).
        self.engine_factory: EngineFactory = engine_factory or quick3d_engine
        self._guard = guard
        self._mode = WorkspaceMode.PLAN
        self._state = View3DState.NOT_STARTED
        self._chrome_visible = True
        self._scene: QGraphicsScene | None = None
        self._clock: SimClock | None = None
        self._location: LocationProvider = lambda: None
        self._ground_season: tuple[float, float, float] | None = None
        self._north: Callable[[], float] = lambda: 0.0
        self._ui_state: Any = None
        self._pane: _Pane3D | None = None
        self._host: EngineHost | None = None
        self._controller: Scene3DController | None = None
        self._forge_worker: ForgeWorker | None = None  # Plant Forge progressive upgrader (L3)
        self._look: LookController | None = None   # the look of the view (L1.4)
        self._input: OrbitInput | None = None
        self._problems_dialog: View3DProblemsDialog | None = None
        #: The session's one camera: created with the workspace, so its pose survives
        #: hide / show, mode switches and an engine that had to be started again.
        self._camera = OrbitCamera()
        #: The (yaw, pitch) the open document is first framed from; None: the default side.
        self._opening_side: tuple[float, float] | None = None
        self._camera_stepped_at = 0.0
        self._shadows_fitted = False
        self._first_frame_seen = False
        self._qml_warnings_seen = 0
        self._graphics_resets_seen = 0  # #809: device resets the notices told of
        self._split_sizes: list[int] | None = None
        self._window_watched: QWidget | None = None
        self._build_pending = False   # a first pass waits for its notice to be painted
        self._retired = 0             # items that lost their Models since the last release
        self._retire_seen = 0         # the sink's own counter as of the last count (#1014)
        self._applied_at = 0.0        # when the pipeline last worked (``_now``)
        self._playback_active = False  # toolbar time/date animation running (#996)
        #: #736: the running engine was started UNSEEN for an agent (only the plan is
        #: shown): it renders pictures, shows nothing and goes after ``AGENT_WARM_MS``
        self._agent_engine = False
        self._agent_unavailable = False
        #: the open document's camera was framed for a view the owner saw (#736): an
        #: engine started again for the same document keeps the owner's pose
        self._framed_document = False
        #: #736: the agent's engine is starting or building (the owner was told so)
        self._agent_preparing = False
        #: #736: the owner's 3D state carried across an engine swapped out for an agent:
        #: photo mode, walking, the drape, the sun path, Cutaway (``_carry_owner_state``)
        self._carried: dict[str, Any] | None = None
        #: What the status line has to say, by kind (``_NOTICE_ORDER``); the first kind
        #: that has a text is shown. A notice stays until what it says is over.
        self._notices: dict[str, str] = {}
        #: #835 review: the status bar was told a recording waits for the hidden view
        self._recording_paused_said: bool = False
        #: ... and anything the status bar was told about a recording (cleared at its end)
        self._recording_status_said: bool = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self._splitter = QSplitter(Qt.Orientation.Horizontal, self)
        self._splitter.setChildrenCollapsible(False)
        self._splitter.addWidget(canvas_view)
        self._splitter.splitterMoved.connect(self._remember_split)
        layout.addWidget(self._splitter)

        self._camera_timer = QTimer(self)
        self._camera_timer.setInterval(CAMERA_STEP_MS)
        self._camera_timer.timeout.connect(self._step_camera)
        # #894: fit the live view's shadow map once the camera rests for SHADOW_FIT_DELAY_MS
        self._shadow_fit_timer = QTimer(self)
        self._shadow_fit_timer.setSingleShot(True)
        self._shadow_fit_timer.timeout.connect(self._fit_resting_shadows)
        self._health_timer = QTimer(self)
        self._health_timer.timeout.connect(self._poll_health)
        # one single-shot timer for both ways a held first pass is let go: 0 ms after
        # its notice was painted, BUILD_NOTICE_WAIT_MS after it was asked for
        self._build_timer = QTimer(self)
        self._build_timer.setSingleShot(True)
        self._build_timer.timeout.connect(self._begin_build)
        self._forge_timer = QTimer(self)
        self._forge_timer.setSingleShot(True)
        self._forge_timer.timeout.connect(self._step_forge)
        # #452: a whole-plan read that outlasts the build notice's wait says so — one
        # notice for a read of a big plan, none for the milliseconds of a small one
        self._updating_timer = QTimer(self)
        self._updating_timer.setSingleShot(True)
        self._updating_timer.timeout.connect(self._show_updating)
        # #736: an engine started for an agent goes this long after its last picture
        self._agent_warm_timer = QTimer(self)
        self._agent_warm_timer.setSingleShot(True)
        self._agent_warm_timer.timeout.connect(self._end_agent_engine)

        self._build_actions()
        self._init_coordinators()
        self._init_selection_and_walk()  # L1.8: its state and the Walk action
        self._init_analysis()            # L2: the Analyze menu's actions and its state
        # on the widget itself too: the shortcuts work whichever button row is shown
        self.addActions(self.mode_actions())
        self._floating = ModeSwitch(self.mode_actions(), self)
        #: True once a host window has taken the switch into its own chrome
        #: (``adopt_mode_switch``): it no longer floats over the canvas.
        self._switch_adopted = False
        self._place_floating()

    # ── wiring ───────────────────────────────────────────────────────────────

    def connect_plan(self, scene: QGraphicsScene, clock: SimClock, location: LocationProvider,
                     command_manager: Any = None, ui_state: Any = None, *,
                     north: Any = None) -> None:
        """What the 3D pipeline reads: the canvas scene, the one sim clock, the garden
        location and, optionally, the store the Split position is kept in.

        ``command_manager`` is no longer read: the scene announces every change of
        its plan itself — the undo stack's among them (``CanvasScene.plan_changed``,
        ADR-060 decision 5) — and the pipeline listens to the scene. The parameter
        keeps its place so that a caller written against the first delivery still
        hands ``ui_state`` to ``ui_state``.

        "The document was replaced" has ONE source in the app:
        ``CanvasScene.document_replaced`` (new, open, recovery load — emitted when
        the old document is about to go, and never for an open that FAILED its
        validation). The workspace listens to it here; nobody tells it by hand."""
        del command_manager
        self._scene, self._clock, self._location = scene, clock, location
        self._north = north or (lambda: 0.0)
        self._ui_state = ui_state
        self._living.connect_clock(clock)  # L5: a new plan date may change today's weather
        connect_qobject(clock.date_changed, self._on_clock_date_changed)
        replaced = getattr(scene, "document_replaced", None)  # a CanvasScene has it
        if replaced is not None:
            replaced.connect(self.document_changed)

    def _build_actions(self) -> None:
        self._mode_group = QActionGroup(self)
        self._mode_group.setExclusive(True)
        specs = (
            (WorkspaceMode.PLAN, self.tr("&Plan"), "Alt+1",
             self.tr("Show the plan only")),
            (WorkspaceMode.VIEW3D, self.tr("&3D"), "Alt+2",
             self.tr("Show the garden in 3D")),
            (WorkspaceMode.SPLIT, self.tr("&Split"), "Alt+3",
             self.tr("Show the plan and the 3D view side by side")),
        )
        self._mode_actions: dict[WorkspaceMode, QAction] = {}
        for mode, text, shortcut, tip in specs:
            action = bind_action(
                text, op="set_workspace_mode", shortcut=shortcut, parent=self,
                triggered=lambda _checked=False, m=mode: self._on_mode_action(m))
            action.setCheckable(True)
            action.setStatusTip(tip)
            action.setToolTip(self.tr("{tip} ({shortcut})").format(tip=tip, shortcut=shortcut))
            self._mode_group.addAction(action)
            self._mode_actions[mode] = action
        self._mode_actions[WorkspaceMode.PLAN].setChecked(True)
        self._reset_action = bind_action(
            self.tr("&Reset 3D View"), op="reset_3d_view", parent=self,
            triggered=lambda _checked=False: self._run_operation("reset_3d_view"))
        self._reset_action.setStatusTip(self.tr("Show the whole garden in the 3D view again"))
        _home = QKeySequence(declare_key(
            "Workspace._build_actions",
            Qt.Key.Key_Home,
            view_only="Only names the Home key in the reset entry's tooltip.",
        )).toString(
            QKeySequence.SequenceFormat.NativeText)
        self._reset_action.setToolTip(
            self.tr("Show the whole garden again ({key})").format(key=_home))
        self._reset_action.setEnabled(False)

    def mode_actions(self) -> list[QAction]:
        """Plan, 3D, Split — checkable and exclusive; the buttons and the menu share them."""
        return [self._mode_actions[mode] for mode in WorkspaceMode]

    @property
    def reset_view_action(self) -> QAction:
        return self._reset_action

    def create_menu(self, parent: QWidget | None = None) -> QMenu:
        """The View menu's entry: a submenu with the three modes, "Reset 3D View" and the
        director's cut (L6)."""
        menu = QMenu(self.tr("&Workspace"), parent)
        menu.addActions(self.mode_actions())
        menu.addSeparator()
        menu.addAction(self._reset_action)
        menu.addSeparator()
        menu.addAction(self._capture.photo_action)
        menu.addAction(self._capture.tour_action)
        return menu

    def _run_operation(self, name: str, *, on_refused: Callable[[str], None] | None = None,
                       **params: Any) -> dict[str, Any] | None:
        """A control of the 3D pane runs its operation (#835): the same body the agent's
        tool runs, with the app's own context (the workspace's own when it stands alone).

        A refusal is not shown: the control keeps what it showed (the caller re-syncs it),
        and the operation's sentence is for the agent. None then (``on_refused`` is told the
        refusal's code, for a control that explains it in the user's language)."""
        from open_garden_planner.core.operations import OPERATIONS, OperationRefused
        from open_garden_planner.ui.operations import view3d as _view3d_operations  # noqa: F401
        from open_garden_planner.ui.operations.context import workspace_context

        try:
            result: dict[str, Any] = OPERATIONS[name].fn(
                workspace_context(self, clock=self._clock), **params)
        except OperationRefused as refused:
            _LOG.debug("3D control %s refused: %s", name, refused.code)
            if refused.code == "recording" and self._capture.recording_file:
                self.point_at_recording()
            if on_refused is not None:
                on_refused(refused.code)
            return None
        return result

    # ── a recording that writes a file (#835 review) ─────────────────────────

    def _on_tour_state_changed(self) -> None:
        """The capture's run changed: the recording notice says what is, and the status
        bar says when the run waits for a hidden view (and stops saying it after)."""
        capture = self._capture
        notice = getattr(self, "_recording_notice", None)
        if notice is not None:
            notice.refresh(capture)
            self._refresh_notices()
        waiting = bool(capture.recording_file and capture.tour_paused
                       and not capture.view_showing())
        if waiting and not self._recording_paused_said:
            self._recording_paused_said = True
            self._recording_status_said = True
            self.recording_status.emit(self.tr(
                "The camera tour recording is paused while the 3D view is hidden. Show the "
                "Garden Plan tab again to go on, or cancel it in the 3D view."))
        elif not waiting and self._recording_paused_said:
            self._recording_paused_said = False
            self._recording_status_said = False
            self.recording_status.emit("")
        if not capture.recording_file and self._recording_status_said:
            self._recording_status_said = False   # the recording is over: so is its word
            self.recording_status.emit("")

    def point_at_recording(self) -> None:
        """A control was refused because a tour records a file: say so in the status bar
        and highlight the pane's recording notice, where it can be cancelled."""
        notice = getattr(self, "_recording_notice", None)
        if notice is not None:
            notice.refresh(self._capture)
            self._refresh_notices()
            notice.flash()
        self._recording_status_said = True
        self.recording_status.emit(self.tr(
            "A camera tour is being recorded, so the 3D view's controls wait until it has "
            "finished. Cancel it in the 3D view's recording notice to use them now."))

    def _on_cancel_recording(self) -> None:
        """The recording notice's Cancel: the agent's ``cancel_3d_recording``."""
        refused: list[str] = []
        self._run_operation("cancel_3d_recording", on_refused=refused.append)
        if refused and getattr(self, "_recording_notice", None) is not None:
            self._recording_notice.say_refused(refused[0])

    @property
    def recording_notice(self) -> RecordingNotice | None:
        """The pane's recording notice (None before the pane is built) - the tests' read."""
        return getattr(self, "_recording_notice", None)

    def _on_mode_action(self, mode: WorkspaceMode) -> None:
        self._run_operation("set_workspace_mode", mode=mode.value)
        self._mode_actions[self._mode].setChecked(True)   # a refusal leaves the mode as it was

    # ── reads ────────────────────────────────────────────────────────────────

    @property
    def mode(self) -> WorkspaceMode:
        return self._mode

    @property
    def view3d_state(self) -> View3DState:
        return self._state

    @property
    def camera(self) -> OrbitCamera:
        return self._camera

    @property
    def controller(self) -> Scene3DController | None:
        """The sync controller — None until 3D was first opened (and after a failed start)."""
        return self._controller

    @property
    def host(self) -> EngineHost | None:
        return self._host

    def at_rest(self) -> bool:
        """True when every deferred step this view runs has finished (#1015).

        The ONE place that knows the list: render measurements (the G7 soak, still
        pictures, picks, leaving walk mode) ask this instead of each reading a
        private timer. Every new deferred step is one line HERE, beside the timer it
        books — a helper in a test module cannot see it, and the failure used to
        appear as an unrelated pixel difference (#531's soak read a frame inside
        #894's unfitted window).

        The steps: the pipeline's own owed work (a pass, a read, the net's quiet
        timer, a held date/season/context regrowth — ``Scene3DController.idle``), the
        forge's admission queue and its timer, the camera's animation, the held first
        pass, the resting view's shadow fit, the analysis X-ray pass and the look's
        deferred sky/fog and cloud-noise rebuilds (#1015 review). The health poll is
        periodic, not a deferred picture.
        """
        try:
            controller = self._controller
            if controller is None or not controller.idle:
                return False
            analysis = getattr(self, "_analysis_coordinator", None)
            if analysis is not None and analysis._xray_timer.isActive():
                return False
            look = self._look
            if look is not None and (
                look._sky_timer.isActive() or look._noise_timer.isActive()
            ):
                return False
            worker = self._forge_worker
            return not (
                self._camera.moving
                or self._camera_timer.isActive()
                or self._build_timer.isActive()
                or self._forge_timer.isActive()
                or self._shadow_fit_timer.isActive()
                or (worker is not None and worker.pending_count > 0)
            )
        except RuntimeError:
            # A destroyed widget tree is not at rest (#1015 review, P2).
            return False

    @property
    def look(self) -> LookController | None:
        """The look controller — None until 3D was first opened (L1.4)."""
        return self._look

    @property
    def living(self) -> WorkspaceLivingCoordinator:
        """The living garden (L5): the Weather menu, the garden's life and lights."""
        return self._living

    def set_weather_forecast(self, place: Any, days: Any) -> None:
        """The app's daily forecast for ``place`` (the ``(lat, lon)`` it was fetched for),
        ``(ISO date, WMO code)`` per day — what "Today's Weather" follows while the plan
        date is today (L5.3)."""
        self._living.set_forecast(place, days)

    def apply_look_settings(self) -> None:
        """The 3D settings changed (the Preferences dialog was accepted): the look
        follows — quality, reduced motion and (L7) the sky model. Nothing to do before 3D was opened:
        the look controller reads the settings when it is built."""
        if self._look is not None:
            self._look.reload_settings()

    @property
    def guard(self) -> Init3DGuard:
        if self._guard is None:
            self._guard = Init3DGuard(default_directory())
        return self._guard

    @property
    def splitter(self) -> QSplitter:
        return self._splitter

    @property
    def pane(self) -> QWidget | None:
        """The 3D pane (None until it was first asked for)."""
        return self._pane

    def status_text(self) -> str:
        return self._status_label.text() if self._pane is not None else ""

    def message_text(self) -> str:
        """The message shown INSTEAD of the 3D view ("" while a view is shown)."""
        pane = self._pane
        if pane is None or pane.body.currentWidget() is not pane.message_page:
            return ""
        return pane.message_label.text()

    def compat_text(self) -> str:
        if self._pane is None or self._compat_label.isHidden():
            return ""
        return self._compat_label.text()

    def problems_text(self) -> str:
        if self._pane is None or self._problems_row.isHidden():
            return ""
        return self._problems_label.text()

    # ── modes ────────────────────────────────────────────────────────────────

    def set_mode(self, mode: WorkspaceMode) -> None:
        self._mode_actions[mode].setChecked(True)
        if mode is self._mode:
            return
        if self._mode is WorkspaceMode.SPLIT:
            # leaving Split: its position is remembered for this session AND kept for
            # the next one, now — while the splitter still has both sides (it used to
            # be saved only by an app that was closed in Split)
            self._remember_split()
            self.save_state()
        self._mode = mode
        # (L1.8) 3D mode keeps the selection: the ring shows it in 3D and the card names
        # it — so the app's shortcuts (Delete, Ctrl+X, Ctrl+D) act on what is SHOWN.
        # This replaces the workspace's stopgap ``clear_selection_hidden_by_3d_mode``.
        if mode is not WorkspaceMode.PLAN:
            if self._agent_engine and self._host is not None and self._state is View3DState.RUNNING:
                # #1271: the unseen engine is taken over for the owner's view (same host,
                # same scene, no rebuild); a takeover that cannot be made falls back to a
                # fresh owner engine
                self._ensure_pane()
                if not self._take_over_unseen_engine():
                    self._ensure_pane()
            else:
                if self._agent_engine:
                    # #736: a still-starting agent engine is unseen and not in the pane;
                    # the owner's view is built as it always is (camera keeps a framed pose)
                    self._end_agent_engine()
                self._ensure_pane()
        pane = self._pane
        # show before hide: the splitter is never without a visible side
        if mode is not WorkspaceMode.VIEW3D:
            self._canvas.setVisible(True)
        if pane is not None:
            pane.setVisible(mode is not WorkspaceMode.PLAN)
            self._pane_switch.setVisible(mode is WorkspaceMode.VIEW3D)
        if mode is WorkspaceMode.VIEW3D:
            self._canvas.setVisible(False)
        if mode is WorkspaceMode.SPLIT:
            self._apply_split()
        self._place_floating()
        self.mode_changed.emit(mode)

    def set_chrome_visible(self, visible: bool) -> None:
        """Fullscreen preview hides the workspace's own controls with the rest of the UI."""
        self._chrome_visible = visible
        if self._pane is not None:
            self._pane.strip.setVisible(visible)
        self._place_floating()
        self._refresh_card()  # L1.8: the card is one of the pane's controls

    def reset_view(self) -> None:
        """Frame the whole plan again (the camera glides there). Asked while walking,
        it leaves walk mode first: "show the whole garden" is the orbit view's."""
        if self._carried is not None:
            # #1061: reset_view() during the build hold clears any carried walk.
            self._carried["walking"] = False
            self._carried["walk_state"] = None
        controller = self._controller
        if controller is None:
            return
        self.set_walking(False)
        self._camera.frame(controller.plan_bounds(), self._aspect())
        self._start_camera()

    def set_camera_pose(
        self,
        *,
        target_x_cm: float | None = None,
        target_y_cm: float | None = None,
        distance_cm: float | None = None,
        azimuth_deg: float | None = None,
        elevation_deg: float | None = None,
        eye_x_cm: float | None = None,
        eye_y_cm: float | None = None,
        heading_deg: float | None = None,
    ) -> dict[str, Any]:
        """Set the live 3D camera pose (orbit or walk) and push it to the host (#1173)."""
        from open_garden_planner.core.scene3d.walk import WalkState

        walk = self._walk
        if self.walking and walk is not None and walk.state is not None:
            st = walk.state
            new_east = st.east if eye_x_cm is None else float(eye_x_cm)
            new_north = st.north if eye_y_cm is None else float(eye_y_cm)
            new_yaw = st.yaw_deg if heading_deg is None else (float(heading_deg) % 360.0)
            walk.place(
                WalkState(new_east, new_north, new_yaw, st.pitch_deg, 0.0, (new_east, new_north))
            )
            self._apply_camera()
            final = walk.state
            pose = self._camera.pose
            return {
                "mode": "walk",
                "target_x_cm": float(pose.target[0]),
                "target_y_cm": float(pose.target[1]),
                "distance_cm": float(pose.distance_cm),
                "azimuth_deg": float(pose.yaw_deg % 360.0),
                "elevation_deg": float(pose.pitch_deg),
                "eye_x_cm": float(final.east) if final is not None else new_east,
                "eye_y_cm": float(final.north) if final is not None else new_north,
                "heading_deg": float(final.yaw_deg % 360.0) if final is not None else new_yaw,
            }

        cur = self._camera.pose
        new_target: tuple[float, float] | None = None
        if target_x_cm is not None or target_y_cm is not None:
            new_target = (
                cur.target[0] if target_x_cm is None else float(target_x_cm),
                cur.target[1] if target_y_cm is None else float(target_y_cm),
            )
        pose = self._camera.set_pose(
            target=new_target,
            distance_cm=distance_cm,
            yaw_deg=azimuth_deg,
            pitch_deg=elevation_deg,
            snap=True,
        )
        self._camera_timer.stop()
        self._apply_camera()
        return {
            "mode": "orbit",
            "target_x_cm": float(pose.target[0]),
            "target_y_cm": float(pose.target[1]),
            "distance_cm": float(pose.distance_cm),
            "azimuth_deg": float(pose.yaw_deg % 360.0),
            "elevation_deg": float(pose.pitch_deg),
            "eye_x_cm": None,
            "eye_y_cm": None,
            "heading_deg": None,
        }

    def adopt_mode_switch(self) -> QWidget:
        """Hand the Plan / 3D / Split row to the window that hosts the workspace.

        On its own the switch floats over the canvas and covers the plan's
        top-left corner (#796). A host with chrome of its own — the main window
        puts it on the tab bar's row — takes it here and lays it out itself.
        WHEN it shows stays the workspace's decision (Plan and Split, with the
        rest of the chrome; in 3D the pane's strip has its own), so the caller
        must not show or hide the widget — only a container around it.
        """
        self._switch_adopted = True
        self._floating.setAutoFillBackground(False)
        self._floating.setFrameShape(QFrame.Shape.NoFrame)
        return self._floating

    def _place_floating(self) -> None:
        visible = self._chrome_visible and self._mode is not WorkspaceMode.VIEW3D
        self._floating.setVisible(visible)
        if visible and not self._switch_adopted:
            self._floating.move(_FLOAT_OFFSET, _FLOAT_OFFSET)
            self._floating.raise_()

    def _apply_split(self) -> None:
        sizes = self._split_sizes
        if sizes is None and self._ui_state is not None and self._ui_state.restore_splitter(
                _SPLITTER_KEY, self._splitter):
            sizes = self._splitter.sizes()
        if sizes is None or len(sizes) != 2 or min(sizes) <= 0:
            half = max(self._splitter.width() // 2, MIN_PANE_WIDTH)
            sizes = [half, half]
        self._splitter.setSizes(sizes)
        self._split_sizes = self._splitter.sizes()

    def _remember_split(self, *_arguments: object) -> None:
        if self._mode is WorkspaceMode.SPLIT and self._pane is not None:
            self._split_sizes = self._splitter.sizes()

    def save_state(self) -> None:
        """Keep the Split position for the next session. Only a real Split is kept:
        called while the mode IS Split — when it is left (``set_mode``) and when the
        app closes in it — and a no-op in the other two modes, whose splitter has one
        side hidden."""
        if (self._ui_state is not None and self._pane is not None
                and self._mode is WorkspaceMode.SPLIT):
            self._ui_state.save_splitter(_SPLITTER_KEY, self._splitter)

    # ── the 3D pane, built on first use ──────────────────────────────────────

    def _ensure_pane(self) -> None:
        if self._pane is None:
            self._build_pane()
        if self._state is View3DState.NOT_STARTED:
            self._start_engine()

    def _build_pane(self) -> None:
        pane = _Pane3D(self._splitter)
        # the row of controls
        strip = pane.strip_layout
        self._pane_switch = ModeSwitch(self.mode_actions(), pane.strip)
        strip.addWidget(self._pane_switch)
        self._reset_button = QToolButton(pane.strip)
        self._reset_button.setDefaultAction(self._reset_action)
        # its words, not the menu's icon (the main window gives the action one, L1.9)
        self._reset_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        self._reset_button.setAutoRaise(True)
        self._reset_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        strip.addWidget(self._reset_button)
        self._build_walk_controls(pane)  # L1.8: the Walk toggle and the eye height
        self._build_analysis_controls(pane)  # L2: the Analyze menu
        self._living.build_controls(pane.strip, strip)  # L5: the Weather menu
        self._capture.build_controls(pane.strip, strip)  # L6: photo mode and the tours
        # the notices, one per line; every sentence wraps (class docstring of the pane)
        notices = pane.notice_layout
        status = QLabel("", pane.notices)
        status.setTextFormat(Qt.TextFormat.PlainText)
        status.setWordWrap(True)
        status.installEventFilter(self)  # its paint starts a held first pass
        status.hide()
        notices.addWidget(status)
        self._status_label = status
        # what 3D could not show: the sentence wraps; "Show List" opens the list
        self._problems_row = QWidget(pane.notices)
        problems = QHBoxLayout(self._problems_row)
        problems.setContentsMargins(0, 0, 0, 0)
        problems.setSpacing(6)
        self._problems_label = QLabel("", self._problems_row)
        self._problems_label.setTextFormat(Qt.TextFormat.PlainText)
        self._problems_label.setWordWrap(True)
        problems.addWidget(self._problems_label, 1)
        self._problems_button = _command_button(self.tr("Show List"), self._problems_row)
        self._problems_button.setToolTip(self.tr("Show which objects are missing from the 3D view"))
        bind_signal(
            self._problems_button.clicked,
            self.show_problems,
            view_only="Opens the list of what the 3D view could not show.",
        )
        problems.addWidget(self._problems_button, 0, Qt.AlignmentFlag.AlignTop)
        self._problems_row.hide()
        notices.addWidget(self._problems_row)
        # the compatibility line, and below it — a row of its own — the way back
        self._compat_label = QLabel("", pane.notices)
        self._compat_label.setTextFormat(Qt.TextFormat.PlainText)
        self._compat_label.setWordWrap(True)
        self._compat_label.hide()
        notices.addWidget(self._compat_label)
        self._compat_button = _command_button("", pane.notices)
        self._compat_button.clicked.connect(self._on_compat_button)
        self._compat_button.hide()
        notices.addWidget(self._compat_button, 0, Qt.AlignmentFlag.AlignLeft)
        self._build_legend(pane)  # L2: the sun path's legend, a line of the notices
        self._capture.build_photo_row(pane.notices, notices)  # L6.1: photo mode's controls
        # #835 review: a recording that writes a file, with its Cancel, whoever started it
        self._recording_notice = RecordingNotice(pane.notices)
        self._recording_notice.cancel_requested.connect(self._on_cancel_recording)
        notices.addWidget(self._recording_notice)
        pane.message_button.clicked.connect(self._on_message_button)
        pane.showing_changed.connect(self._on_pane_showing)
        pane.strip.setVisible(self._chrome_visible)
        pane.hide()
        self._splitter.addWidget(pane)
        self._splitter.setCollapsible(self._splitter.indexOf(pane), False)
        self._build_card(pane)  # L1.8: the info card, BELOW the view
        self._pane = pane

    def _start_engine(self, *, unseen: bool = False) -> None:
        """Build the engine and the pipeline — the first time 3D is asked for, and
        again after "Try again". Opening 3D never takes the 2D app down: whatever
        this raises becomes a message in the pane.

        ``unseen`` (#736): for an agent while only the plan is shown — the host is NOT
        put into the pane: it renders in a window nobody sees (``show_unseen``), and
        the pipeline runs for its pictures (``_engine_serving``)."""
        pane, scene, clock = self._pane, self._scene, self._clock
        if pane is None:
            return
        if scene is None or clock is None:
            _LOG.error("The 3D workspace was asked for 3D before connect_plan() gave it a plan")
            return
        guard = self.guard
        mode = guard.begin()
        if mode is RenderMode.OFF:
            # a start in software mode died too: nothing is left to fall back to, and
            # trying again would be the same death. The way back is in the strip.
            self._set_state(View3DState.UNAVAILABLE)
            pane.show_message(self.tr(
                "3D is switched off on this computer: it did not start, not even in "
                "compatibility mode (software rendering). The rest of the application is "
                "not affected."))
            self._update_compat_notice()
            return
        software = mode is RenderMode.SOFTWARE
        host: EngineHost | None = None
        orbit: OrbitInput | None = None
        look: LookController | None = None
        controller: Scene3DController | None = None
        try:
            from .look_controller import LookController
            from .orbit_input import OrbitInput
            from .sync_controller import Scene3DController

            host, sink = self.engine_factory(software)
            if not software and host.is_software_adapter():
                software = True
                self._running_software = True
                self._update_compat_notice()
            else:
                self._running_software = software
            container = None if unseen else host.container(pane)
            orbit = OrbitInput(self._camera, self._view_height, parent=self)
            orbit.ground_context_requested.connect(self.ground_context_requested)
            host.install_event_filter(orbit)
            from .ground_bake import GroundBaker

            # the look (L1.4): the render mode decides sky, wind and the automatic
            # preset together — in compatibility mode no sky (a light probe costs
            # seconds there), no wind (an animated view renders continuously) and
            # ``auto`` = low (ADR-059 addendum)
            look = LookController.from_settings(host, software=software, parent=self)
            # ONE baker for this engine's life: it holds the ground's tiles, and paints
            # for at most its budget (10 ms) a pass — the controller runs the rest
            controller = Scene3DController(scene, clock, self._location, sink, parent=self,
                                           ground_baker=GroundBaker(), north=self._north)
            from ...core.scene3d.look import PRESET_SPECS

            controller.set_lawn_blades(PRESET_SPECS[look.preset].lawn_blades)
            look.preset_changed.connect(
                lambda preset: controller.set_lawn_blades(PRESET_SPECS[preset].lawn_blades))
        except Exception as error:  # noqa: BLE001 - an import, the scene file, anything
            guard.init_failed()
            _log_failure("The 3D view could not be started", error)
            if look is not None:
                look.shutdown()
                look.deleteLater()
            if controller is not None:
                controller.shutdown()
                controller.deleteLater()
            if orbit is not None:
                orbit.deleteLater()
            if host is not None:
                self._close_host(host)
            if self._agent_engine:
                # #1061: an unseen agent-only startup failure must never flip the
                # owner's pane to FAILED or block the owner's first 3D open.
                self._fail_unseen_engine("startup failed", error)
                return
            self._set_state(View3DState.FAILED)
            pane.show_message(
                self.tr("The 3D view could not be started. The rest of the application "
                        "is not affected.\n\nDetails: {error}").format(error=clip_text(error)),
                self.tr("Try Again"))
            # "Try Again" asks for the same mode again. When that mode is compatibility
            # mode, the way back to the graphics card must be on screen here too.
            self._update_compat_notice()
            return
        try:
            self._host, self._controller, self._input = host, controller, orbit
            # #531/#1014: the sink's own counter says which items really lost Models
            # (a regrowth that reloads its Models in place loses none). ONE counter,
            # on the protocol: no second estimate of "items whose geometry changed".
            self._retire_seen = sink.items_retired
            self._ground_season = None
            self._look = look
            look.set_southern(self._southern())  # L5: where the place's noon stands
            if self._playback_active:
                look.hold_preset(True)
            self._living.wire(look)  # L5: the plan's weather, the life switch
            if self.engine_factory is quick3d_engine:
                from ...core.plant_forge import ForgeCache
                from .forge_worker import ForgeWorker

                # Render gates use the production path too.
                self._forge_worker = ForgeWorker(
                    sink, cache=ForgeCache(max_entries=256), background=True,
                    # the plants' seasons, and from them the garden's life (L5)
                    season_sink=self._living.season_sink(host),
                )
                controller.set_plant_preparer(self._forge_worker.prepare_for_sync)
            else:
                self._forge_worker = None
            orbit.moved.connect(self._start_camera)
            orbit.reset_requested.connect(self.reset_view)
            self._wire_selection(host, orbit, controller)  # L1.8: the click, the ring, the card
            self._wire_analysis(host, orbit, controller)   # L2: drapes, sun path, probe, jumps
            if not unseen:   # #736: the owner's photo and tour actions stay as the owner left them
                self._capture.set_enabled(True)            # L6: pictures can be taken now
            controller.applied.connect(self._on_applied)
            controller.scene_reset.connect(self._on_scene_reset)
            controller.capturing_changed.connect(self._on_capturing_changed)
            controller.problems_changed.connect(self._update_problems)
            controller.document_shown.connect(self._on_document_shown)
            controller.failed.connect(self._on_sync_failed)
            if container is not None:
                pane.show_engine(container)
            else:
                host.show_unseen()   # #736: a window nobody sees; the pane keeps its message
            self._first_frame_seen = False
            self._qml_warnings_seen = 0
            self._graphics_resets_seen = 0
            if unseen:
                # #736: nothing of the owner's 3D menu comes alive for an engine nobody sees
                for action in (self._walk_action, *self._analysis_actions()):
                    action.setEnabled(False)
            else:
                self._reset_action.setEnabled(True)
                self._restore_owner_state()   # #736: what an agent's engine swap carried
            if not unseen:
                self._apply_photo_preview()
            self._set_state(View3DState.STARTING)
            self._update_compat_notice()
            self._watch_window()
            self._on_pane_showing(pane.isVisible())
        except Exception as error:  # noqa: BLE001 - setup or activation failure (#1061)
            guard.init_failed()
            _log_failure("The 3D view could not be started", error)
            if self._agent_engine:
                self._fail_unseen_engine("startup/wiring failed", error)
                return
            self._stop_engine()
            self._set_state(View3DState.FAILED)
            pane.show_message(
                self.tr("The 3D view could not be started. The rest of the application "
                        "is not affected.\n\nDetails: {error}").format(error=clip_text(error)),
                self.tr("Try Again"))
            self._update_compat_notice()
            return

    # ── shown / hidden ───────────────────────────────────────────────────────

    def _engine_serving(self) -> bool:
        """The pipeline runs: the 3D pane is shown, or an engine runs unseen for an
        agent (#736). The camera's animation, the look's wind and the notices follow
        the pane alone (``_pane_is_showing``)."""
        return self._pane_is_showing() or (self._agent_engine and self._host is not None)

    def _pane_is_showing(self) -> bool:
        pane = self._pane
        if pane is None or not pane.isVisible():
            return False
        window = self.window()
        return not (window is not None and window.isMinimized())

    def _on_pane_showing(self, _shown: bool = False) -> None:
        shown = self._pane_is_showing()
        viewing = shown and not self._wipe_shown()  # the wipe stands in the view's place
        if self._look is not None:
            self._look.set_showing(viewing)  # wind and frame sampling: only while shown
        if self._analysis is not None:
            self._analysis.set_active(shown)  # L2: overlays sent only while shown
        showing = self._engine_serving()   # #736: the pipeline runs for an agent's picture too
        controller = self._controller
        if controller is None or self._host is None:
            self._health_timer.stop()
            self._camera_timer.stop()
            self._shadow_fit_timer.stop()
            self._drop_held_build()
            return
        if not showing:
            self._drop_held_build()
            self._forge_timer.stop()
            # a hidden view is not "updating" anything: the read is dropped with it
            self._updating_timer.stop()
            self._say(_NOTICE_UPDATING, "")
            controller.set_active(False)
            self._health_timer.stop()
            self._camera_timer.stop()
            self._shadow_fit_timer.stop()
            self._set_shadows_fitted(False)
            if not self._first_frame_seen:
                # The poll that confirms the first frame has just stopped. A start
                # marker left on disk now would be read as a death by a second
                # instance ten minutes from here (``init_guard``): take it away …
                self.guard.abandon()
            return
        if not self._first_frame_seen:
            self.guard.mark_again()  # … and put it back while a first frame is awaited
        self._health_timer.start(HEALTH_SLOW_MS if self._first_frame_seen else HEALTH_FAST_MS)
        self._apply_camera()
        if self._pane_is_showing():
            self._start_camera()
        if self._forge_worker is not None and self._forge_worker.pending_count:
            self._forge_timer.start(10)
        if controller.active or self._build_pending:
            return
        if controller.dirty:
            self._announce_build()  # a pass is owed: its notice is painted first
        else:
            controller.set_active(True)

    def _announce_build(self) -> None:
        """Say "Building the 3D view…" and start the pipeline only once that was
        PAINTED (module docstring). The controller stays paused until then."""
        controller = self._controller
        if controller is None or self._build_pending:
            return
        self._say(_NOTICE_BUILDING, self.tr("Building the 3D view…"))
        label = self._status_label
        if not label.isVisible():
            # the controls are hidden (fullscreen preview): there is no notice to wait for
            controller.set_active(True)
            return
        self._build_pending = True
        label.update()
        self._build_timer.start(BUILD_NOTICE_WAIT_MS)

    def _begin_build(self) -> None:
        """The notice was painted (or will not be): let the held pass go."""
        if not self._build_pending:
            return
        self._drop_held_build()
        controller = self._controller
        if controller is not None and self._engine_serving():
            controller.set_active(True)

    def _drop_held_build(self) -> None:
        self._build_pending = False
        self._build_timer.stop()

    def _on_capturing_changed(self, reading: bool) -> None:
        """#452: a whole-plan read started or ended. Its note appears only if the read
        outlasts ``BUILD_NOTICE_WAIT_MS`` — the milliseconds of a normal plan's read
        must not flicker the status line."""
        if reading:
            self._updating_timer.start(BUILD_NOTICE_WAIT_MS)
            return
        self._updating_timer.stop()
        self._say(_NOTICE_UPDATING, "")

    def _show_updating(self) -> None:
        # the timer is stopped by the read's end (``_on_capturing_changed``), so if it
        # fired the read is still running: say it
        self._say(_NOTICE_UPDATING, self.tr("Updating the 3D view…"))

    # ── the status line: one notice at a time, each until what it says is over ──

    def _say(self, kind: str, text: str) -> None:
        """Set one notice of the status line — or, with an empty text, withdraw it."""
        if text:
            self._notices[kind] = text
        else:
            self._notices.pop(kind, None)
        self._refresh_notices()

    def _refresh_notices(self) -> None:
        """Show the first notice that has something to say (``_NOTICE_ORDER``), and the
        notices' part of the strip only while anything in it does."""
        pane = self._pane
        if pane is None:
            return
        text = next((self._notices[kind] for kind in _NOTICE_ORDER if kind in self._notices), "")
        label = self._status_label
        if label.text() != text:
            label.setText(text)
        label.setVisible(bool(text))
        pane.notices.setVisible(bool(text) or self._capture.photo_row_open or not (
            self._problems_row.isHidden() and self._compat_label.isHidden()
            and self._compat_button.isHidden() and self._legend.isHidden()
            and self._recording_notice.isHidden()))

    def _watch_window(self) -> None:
        window = self.window()
        if window is not None and window is not self._window_watched:
            if self._window_watched is not None:
                self._window_watched.removeEventFilter(self)
            window.installEventFilter(self)
            self._window_watched = window

    def eventFilter(self, watched: QObject | None, event: QEvent | None) -> bool:  # noqa: N802
        if event is None:
            return False
        # a minimised window still calls its children "visible": the pipeline pauses anyway
        if watched is self._window_watched and event.type() == QEvent.Type.WindowStateChange:
            self._on_pane_showing()
        elif (self._build_pending and event.type() == QEvent.Type.Paint
              and watched is self._status_label):
            # A filter runs BEFORE the label paints. The held pass starts from the
            # event loop — after this paint, and the flush that follows it, are done.
            self._build_timer.start(0)
        return False

    # ── camera ───────────────────────────────────────────────────────────────

    def _view_height(self) -> float:
        host = self._host
        if host is None:
            return 0.0
        try:
            return float(host.view_size()[1])
        except Exception:  # noqa: BLE001 - a host that is gone has no size
            return 0.0

    def _aspect(self) -> float:
        host = self._host
        if host is not None:
            try:
                width, height = host.view_size()
                if width > 0.0 and height > 0.0:
                    return float(width) / float(height)
            except Exception:  # noqa: BLE001 - as above
                _LOG.debug("3D workspace: no view size for the aspect", exc_info=True)
        return 16.0 / 9.0

    def _camera_now(self) -> tuple[Any, Any, float]:
        """``(eye, target, fov)`` the view is shown from: the walker's eye while walking
        (L1.8; the orbit pose rests), else the orbit pose."""
        walk = self._walk
        if walk is not None and walk.active:
            eye, target, fov = walk.camera()
            return eye, target, fov
        pose = self._camera.pose
        return pose.eye, pose.target_scene, FOV_DEG

    def _apply_camera(self) -> None:
        host = self._host
        if host is None:
            return
        eye, target, fov = self._camera_now()
        try:
            host.set_camera(eye, target, fov)
        except Exception:  # noqa: BLE001 - the health poll reports a host that died
            _LOG.debug("3D workspace: the camera could not be set", exc_info=True)
        self._schedule_xray()  # L2.4: the occluders follow the camera once it rests
        self._schedule_shadow_fit()  # #894: fit shadows once the camera rests
        self._living.camera_moved(target)  # L5: the lamps that light are the nearest
        worker = self._forge_worker
        if worker is not None:
            forward = (float(target[0] - eye[0]), float(target[1] - eye[1]), float(target[2] - eye[2]))
            worker.update_camera(eye, forward)
            if worker.pending_count and self._engine_serving():
                self._forge_timer.start(10)

    def _set_shadows_fitted(self, fitted: bool) -> None:
        """Switch the live host's shadow-map fit only when the state actually changes (#894)."""
        host = self._host
        if host is None:
            self._shadows_fitted = False
            return
        if self._shadows_fitted == fitted:
            return
        try:
            host.set_fitted_shadows(fitted)
            self._shadows_fitted = fitted
        except Exception:  # noqa: BLE001 - the health poll reports a host that died
            _LOG.debug("3D workspace: shadow-map fit could not be updated", exc_info=True)

    def _schedule_shadow_fit(self) -> None:
        """Unlock the shadow map during camera motion and schedule a sharp fit at rest (#894)."""
        self._set_shadows_fitted(False)
        self._shadow_fit_timer.stop()
        if (self._host is not None and self._pane_is_showing()
                and not self._camera.moving and not self._camera_timer.isActive()):
            self._shadow_fit_timer.start(SHADOW_FIT_DELAY_MS)

    def _fit_resting_shadows(self) -> None:
        if (self._host is not None and self._pane_is_showing()
                and not self._camera.moving and not self._camera_timer.isActive()):
            self._set_shadows_fitted(True)

    def _start_camera(self) -> None:
        if self._camera.moving and self._pane_is_showing():
            self._set_shadows_fitted(False)
            self._shadow_fit_timer.stop()
            if not self._camera_timer.isActive():
                self._camera_stepped_at = time.perf_counter()
                self._camera_timer.start()

    def _step_camera(self) -> None:
        now = time.perf_counter()
        moving = self._camera.step(now - self._camera_stepped_at)
        self._camera_stepped_at = now
        if not moving or not self._pane_is_showing():
            self._camera_timer.stop()  # at rest: no idle wake-ups
        self._apply_camera()

    def _on_document_shown(self) -> None:
        """The first pass of a document is in the engine: frame it, at once."""
        controller = self._controller
        if controller is None:
            return
        if not self._framed_document and not self._agent_engine:
            # framed ONCE per document, for a view the owner sees (#736): an engine an agent
            # started unseen has no pane to fit, and an engine started again for the same
            # document must not move a camera the owner already turned
            self._camera.frame(controller.plan_bounds(), self._aspect(), snap=True,
                               side=self._opening_side)
            self._framed_document = True
        self._apply_camera()
        self._capture.document_shown()  # the new camera gives photo mode's blur its point
        if not self._agent_engine:   # the owner's own engine: what was carried is done
            carried, self._carried = self._carried, None
            if carried is not None:
                self._restore_carried_document_state(carried)

    def set_opening_side(self, side: tuple[float, float] | None) -> None:
        """The (yaw, pitch) the open document is first seen from in 3D, or None for the
        default side. Said by the window after it opened a bundled example: the default
        side looks into a late sun, and over a garden wall sees the wall (#940). It
        holds until the next document; "Reset 3D View" still goes to the default side.

        Only remembered here: the document's first pass through the engine frames it
        (``_on_document_shown``), and that pass comes after the window has opened the
        file, whether 3D is shown now or first shown later."""
        self._opening_side = side

    # ── the pipeline's reports ───────────────────────────────────────────────

    def document_changed(self) -> None:
        """A new, opened or recovered plan replaces the scene's content — the slot of
        ``CanvasScene.document_replaced`` (``connect_plan``).

        The signal comes when the OLD document is about to go, so nothing is read
        from the scene here: this sets flags, and the pass they ask for runs with a
        later turn of the event loop, when the new document is in the scene. While
        3D is shown, that first pass is held like the very first one: it costs the
        sum of the plan's items, so its notice is painted first. While 3D is hidden
        this leaves flags only (the controller is paused). An open that fails its
        validation never gets here: the view, its camera and what it remembers of
        the plan stay as they were."""
        self._living.document_changed()  # L5: the forecast was the old document's place
        self._opening_side = None  # the old document's; an example says its own after it opened
        self._framed_document = False  # #736: the new document is framed when first shown
        self._carried = None  # … and what an engine swap carried was the old document's view
        controller = self._controller
        if controller is None:
            return
        self.set_walking(False)  # L1.8: the walker's world is gone with the document
        self._capture.document_changed()  # L6: a tour and a focus were the old document's
        self._analysis_document_changed()  # L2: the probe, the sweep, the jump, the wipe
        self._forge_timer.stop()
        if self._forge_worker is not None:
            self._forge_worker.clear()
        controller.document_changed()
        # … and so is what was selected. NOT read from the scene: the old items are
        # still in it (and still selected) when the signal comes. The new document
        # starts with nothing selected; a selection made in it arrives as the canvas's
        # own selectionChanged, and the card is refreshed with the document's first pass.
        controller.set_selection(())
        if controller.active and self._pane_is_showing():
            controller.set_active(False)  # whatever pass is on its way finds it paused
            self._announce_build()

    def location_changed(self, *_arguments: object) -> None:
        self._living.place_changed()  # L5: the forecast was the old place's
        if self._look is not None:
            self._look.set_southern(self._southern())  # L5: and so was its noon
        if self._controller is not None:
            self._controller.refresh_sun()
            # #943: a hemisphere switch changes seasonal_ground_tint, so baked LAWN
            # tiles and 3D blades must re-snapshot alongside the meadow shader uniform.
            if (self._controller.season_date is not None
                    and seasonal_ground_tint(
                        self._controller.season_date, plan_latitude(self._location()),
                    ) != self._ground_season):
                self._controller.mark_dirty()
        if self._analysis is not None:
            self._analysis.location_changed()  # L2: the sun path is the place's
            self._update_legend()
        self._refresh_forge()

    def north_changed(self, *_arguments: object) -> None:
        """The plan's north orientation changed (#663): relight the 3D sun and
        rebuild the sun path and compass for the new frame."""
        if self._controller is not None:
            self._controller.refresh_sun()
        if self._analysis is not None:
            self._analysis.north_changed()
            self._update_legend()

    def set_playback_active(self, active: bool) -> None:
        """Hold automatic quality changes and defer RHI cache drops during toolbar playback (#996)."""
        flag = bool(active)
        if flag == self._playback_active:
            return
        self._playback_active = flag
        if self._look is not None:
            self._look.hold_preset(flag)
        if not flag and self._retired >= RELEASE_NOW_RETIRED and self._pane_is_showing():
            self._release_engine_caches()

    def _on_clock_date_changed(self, day: Any) -> None:
        """Evaluate seasonal plant shader uniforms on every date step (#995)."""
        worker = self._forge_worker
        if worker is None or not self._pane_is_showing():
            return
        loc = self._location()
        frost = loc.get("frost_dates") if isinstance(loc, Mapping) else None
        worker.scrub_date(
            day,
            latitude_deg=plan_latitude(loc),
            frost_dates=frost if isinstance(frost, Mapping) else None,
        )

    def _on_applied(self, report: TickReport) -> None:
        if self._agent_preparing:   # #736: the pass may make the agent's engine ready
            QTimer.singleShot(0, self._check_agent_ready)
        # A pass went through: the build is over, and so is a failed update. What the
        # ENGINE reported is not: that notice stays until the engine is gone (it used
        # to be erased by the next pass — one edit, and the only sign of it was lost).
        self._notices.pop(_NOTICE_BUILDING, None)
        self._notices.pop(_NOTICE_SYNC, None)
        self._refresh_notices()
        self._living.on_applied(report)  # L5: the garden lights may have moved
        if report.ground_pass:
            # pending ground tiles painted, nothing else: the sun did not move (a
            # set_sun would restart the look's stale-sky timer on every slice) and no
            # Model was destroyed (taking it as "the pipeline worked" would push the
            # quiet-time release back for as long as the ground paints)
            return
        # the look follows the sun the PIPELINE sent — the same pass, the same sun
        if self._look is not None and self._controller is not None:
            self._look.pause_auto_sample()
            self._look.set_sun(self._controller.sync.sun)
        self._show_ground_season()
        self._applied_at = _now()
        self._count_retired()
        if self._retired >= RELEASE_NOW_RETIRED and not self._playback_active:
            self._release_engine_caches()  # a flood: not worth waiting for quiet
        if report.snapshot and self._forge_worker is not None:
            worker = self._forge_worker
            if report.recovered and self._controller is not None:
                worker.invalidate(self._controller.sync.records)
            else:
                worker.invalidate((*report.changes.added, *report.changes.geometry))
            self._refresh_forge()

    def _southern(self) -> bool:
        """The plan's place lies south of the equator (no location: the phenology's
        default, a northern one)."""
        return plan_latitude(self._location()) < 0.0

    def _show_ground_season(self) -> None:
        """Give the ground the plan date's grass colour (#943), when it changed."""
        host, controller = self._host, self._controller
        if host is None or controller is None or controller.season_date is None:
            return
        # #531: the date the lawns show - the plan date's, but not while it keeps changing
        tint = seasonal_ground_tint(controller.season_date, plan_latitude(self._location()))
        if tint == self._ground_season:
            return
        self._ground_season = tint
        try:
            host.set_meadow_season(tint)
        except Exception as error:  # noqa: BLE001 - the look never takes the view down
            _LOG.debug("3D workspace: the seasonal meadow tint could not be set", exc_info=error)

    def _refresh_forge(self) -> None:
        worker, controller = self._forge_worker, self._controller
        if worker is None or controller is None:
            return
        loc = self._location()
        frost = loc.get("frost_dates") if isinstance(loc, Mapping) else None
        eye, target, _fov = self._camera_now()
        forward = (float(target[0] - eye[0]), float(target[1] - eye[1]), float(target[2] - eye[2]))
        worker.submit_snapshot(
            controller.sync.records.values(), camera_pos=eye, camera_forward=forward,
            plan_date=controller.pass_date,
            latitude_deg=plan_latitude(loc),
            frost_dates=frost if isinstance(frost, Mapping) else None,
        )
        if worker.pending_count and self._engine_serving():
            self._forge_timer.start(10)

    def _on_scene_reset(self) -> None:
        """The sink was rebuilt under the forge: its queue belongs to the old scene."""
        self._forge_timer.stop()
        if self._forge_worker is not None:
            self._forge_worker.clear()

    def _step_forge(self) -> None:
        """Upgrade up to a small slice of visible plants to forged 3D models per event-loop turn."""
        worker = self._forge_worker
        if worker is None or not self._engine_serving() or self._controller is None:
            return
        try:
            upgraded = worker.step(max_items=16)
        except Exception as error:  # recover through SceneSync's one reset path
            _log_failure("Plant Forge could not update the 3D view", error)
            worker.clear()
            self._controller.reset()
            return
        if upgraded:
            if self._look is not None:
                self._look.pause_auto_sample()
            self._applied_at = _now()
            self._count_retired()
            if self._retired >= RELEASE_NOW_RETIRED and not self._playback_active:
                self._release_engine_caches()
        if worker.pending_count > 0 and self._engine_serving():
            self._forge_timer.start(10)
        elif self._agent_preparing:
            self._check_agent_ready()

    def _count_retired(self) -> None:
        """Add the items that lost their Models since the last count: the sink's own
        ``items_retired`` — the ONE counter (#531, #1014). A sink that lost Models
        outside a pass (a reset's ``clear()``) is caught here too, because the
        counter is a fact about the sink, not a per-pass estimate."""
        controller = self._controller
        if controller is None:
            return
        now = controller.sync.sink.items_retired
        self._retired += max(0, now - self._retire_seen)
        self._retire_seen = now

    def _release_engine_caches(self) -> None:
        """Tell the engine to let go of the graphics state Qt keeps for Models that
        were destroyed (module docstring). The count starts again whatever the host
        says: a host that cannot release is asked once per threshold, never in a loop."""
        host = self._host
        self._retired = 0
        if host is None:
            return
        try:
            host.release_cached_resources()
        except Exception as error:  # noqa: BLE001 - memory hygiene must never take the view down
            _log_failure("The 3D view could not release its cached graphics state", error)

    def _on_sync_failed(self, message: str) -> None:
        if self._agent_engine:
            self._fail_unseen_engine("scene sync failed", message)
            return
        self._say(_NOTICE_SYNC, self.tr(
            "The 3D view could not be updated. It will try again with the next change."))

    def _update_problems(self) -> None:
        controller = self._controller
        count = controller.problem_count if controller is not None else 0
        partial = controller is not None and controller.ground_problems.incomplete
        if count == 0 and not partial:
            self._problems_row.hide()
        else:
            if count == 0:
                text = self.tr("The 3D ground does not show all of the plan")
            elif count == 1:
                text = (self.tr("1 object is not shown in 3D; the 3D ground does not show "
                                "all of the plan") if partial
                        else self.tr("1 object is not shown in 3D"))
            elif partial:
                text = self.tr("{count} objects are not shown in 3D; the 3D ground does not "
                               "show all of the plan").format(count=count)
            else:
                text = self.tr("{count} objects are not shown in 3D").format(count=count)
            self._problems_label.setText(text)
            self._problems_row.show()
        self._refresh_notices()
        dialog = self._problems_dialog
        if dialog is not None and dialog.isVisible():
            self._fill_problems(dialog)

    def show_problems(self) -> None:
        """Open (or raise) the list of what 3D could not show."""
        from .problems_dialog import View3DProblemsDialog

        dialog = self._problems_dialog
        if dialog is None:
            dialog = View3DProblemsDialog(self)
            dialog.item_chosen.connect(self.select_item)
            self._problems_dialog = dialog
        self._fill_problems(dialog)
        dialog.show()
        dialog.raise_()

    @property
    def problems_dialog(self) -> View3DProblemsDialog | None:
        return self._problems_dialog

    def _fill_problems(self, dialog: View3DProblemsDialog) -> None:
        """Fill the list: at most ``MAX_PROBLEM_ROWS`` rows, and ONE walk over the scene
        for all their names. (It looked every row's item up by walking the scene: rows
        x items on the GUI thread, again on every change while the list was open —
        3,000 rows over 3,000 items took 3.1 s, and one plan with duplicated ids is
        enough to get them.)"""
        from .problems_dialog import problems_of

        controller = self._controller
        if controller is None:
            dialog.set_problems((), lambda _item_id: "")
            return
        problems = problems_of(controller.skipped, controller.failures,
                               controller.ground_problems)
        wanted = {problem.item_id for problem in problems[:MAX_PROBLEM_ROWS]}
        names: dict[str, str] = {}
        scene = self._scene
        if scene is not None and wanted:
            for item in scene.items():
                item_id = str(getattr(item, "item_id", ""))
                if item_id in wanted and item_id not in names:  # the topmost of a duplicated id
                    names[item_id] = str(getattr(item, "name", "") or "")
        dialog.set_problems(problems, lambda item_id: names.get(item_id, ""),
                            max_rows=MAX_PROBLEM_ROWS)

    def _find_item(self, item_id: str | None) -> Any:
        from open_garden_planner.ui.canvas.select_by_id import item_with_id

        if not item_id:
            return None
        scene = self._scene
        return None if scene is None else item_with_id(scene, item_id)

    def select_item(self, item_id: str) -> None:
        """Select the item on the plan and scroll the plan to it (a row of the problems
        list was activated) — through the app's ONE select-by-id path,
        ``ui/canvas/select_by_id.py``, which the Diagnostics, Canopy and Guilds panels
        use too: its group when it is in one, nothing when its layer is locked."""
        from open_garden_planner.ui.canvas.select_by_id import select_by_ids

        scene, item = self._scene, self._find_item(item_id)
        if scene is None or item is None:
            return
        if self._mode is WorkspaceMode.VIEW3D:
            # an item of this list is one the 3D view does NOT show — no ring can mark
            # it — so the plan is shown, where it is selected and centred
            self.set_mode(WorkspaceMode.SPLIT)
        select_by_ids(scene, (item_id,))
        center_on = getattr(self._canvas, "centerOn", None)
        if callable(center_on) and self._canvas.isVisible():
            center_on(item)

    # ── health: first frame, graphics failure, QML warnings ──────────────────

    def _fail_unseen_engine(self, reason: str, error: object) -> None:
        """Tear down an unseen agent-only engine on any failure without touching owner state (#1061)."""
        _LOG.error("3D unseen agent engine %s: %s", reason, log_text(error))
        self._agent_engine = False
        self._agent_unavailable = True
        self._agent_warm_timer.stop()
        self._set_agent_preparing(False)
        self._stop_engine(keep_closed_dialog=True)
        self._set_state(View3DState.NOT_STARTED)
        self.guard.abandon()

    def _poll_health(self) -> None:
        host = self._host
        if host is None:
            self._health_timer.stop()
            return
        try:
            health = host.health()
        except Exception as poll_error:  # noqa: BLE001 - host health failure (#1061)
            if self._agent_engine:
                self._fail_unseen_engine("health poll failed", poll_error)
                return
            self._graphics_failed(str(poll_error))
            return
        error = getattr(health, "scene_graph_error", None)
        if error:
            self._graphics_failed(str(error))
            return
        if not self._first_frame_seen and int(getattr(health, "frames_presented", 0)) >= 1:
            self._first_frame_seen = True
            self._agent_unavailable = False
            self.guard.confirm_first_frame()
            self._set_state(View3DState.RUNNING)
            self._health_timer.setInterval(HEALTH_SLOW_MS)
        if self._agent_preparing:
            # #1271 senior review P1: a warm handover starts on an engine whose first
            # frame was seen long ago; the next health poll clears the "preparing"
            # notice once its scene is idle again.
            self._check_agent_ready()
        resets = int(getattr(health, "graphics_resets", 0))
        if resets > self._graphics_resets_seen:
            # #809: the graphics device was lost (Qt tore its scene graph down; its render
            # loop is to build it again on the next frame - not observed here, so the
            # notice promises nothing); a picture taken across it was refused
            # (``CaptureIncomplete``). Said once per reset.
            self._graphics_resets_seen = resets
            _LOG.warning("3D view: the graphics device was reset (%d so far)", resets)
            self._say(_NOTICE_ENGINE, self.tr(
                "The graphics device was reset. A picture taken at that moment was not "
                "saved."))
        warnings = int(getattr(health, "qml_warning_count", 0))
        if warnings > self._qml_warnings_seen:
            self._qml_warnings_seen = warnings
            self._say(_NOTICE_ENGINE, self.tr(
                "The 3D view reported a problem. Details are in the log file."))
        if (self._retired >= RELEASE_AFTER_RETIRED and self._pane_is_showing()
                and not self._playback_active
                and (self._forge_worker is None or self._forge_worker.pending_count == 0)
                and _now() - self._applied_at >= RELEASE_IDLE_S):
            self._release_engine_caches()

    def _graphics_failed(self, error: str) -> None:
        """Qt could not create the graphics device: this host will never show a frame.
        Not a crash — the marker goes; the view is closed for the session, no retry.
        An unseen agent engine's failure (#1061) tears down only the unseen engine so
        the owner can still open 3D normally."""
        guard, pane = self.guard, self._pane
        if self._agent_engine:
            self._fail_unseen_engine("graphics failed", error)
            return
        guard.graphics_failed()
        _LOG.error("3D is unavailable on this graphics device: %s", log_text(error))
        self._stop_engine()
        self._set_state(View3DState.UNAVAILABLE)
        if pane is None:
            return
        offer = guard.mode is RenderMode.HARDWARE and not guard.software_requested()
        pane.show_message(
            self.tr("3D is unavailable on this graphics device. The rest of the application "
                    "is not affected.\n\nDetails: {error}").format(error=clip_text(error)),
            self.tr("Use Compatibility Mode Next Time") if offer else "")
        self._update_compat_notice()

    def _update_compat_notice(self) -> None:
        """The compatibility line of the strip, and "Try Hardware Next Time".

        Shown in EVERY state of the pane — running, failed to start, no graphics
        device, switched off — whenever this session does not render on the graphics
        card or the next one will not (the compat flag is on). The button is there
        whenever the flag is: a machine that cannot start in software mode either had
        no way back otherwise (only "Try Again", which asked for software again)."""
        if self._pane is None:
            return
        guard = self.guard
        flagged = guard.software_requested()
        died = guard.reason is ModeReason.PREVIOUS_START_DIED
        running = self._state in (View3DState.STARTING, View3DState.RUNNING)
        software_active = (guard.mode is RenderMode.SOFTWARE) or getattr(self, "_running_software", False)
        if software_active and running:
            text = (self.tr("3D is running in compatibility mode (software rendering) because "
                            "it did not start properly last time.") if died
                    else self.tr("3D is running in compatibility mode (software rendering)."))
        elif guard.mode is RenderMode.SOFTWARE:  # … and it did not get as far as running
            text = self.tr("Compatibility mode (software rendering) is switched on.")
        elif guard.mode is RenderMode.OFF:
            text = self.tr("3D is switched off: it did not start in compatibility mode "
                           "(software rendering) either.")
        elif flagged:  # this session is on the graphics card; the next one will not be
            text = self.tr("Compatibility mode will be used the next time the application starts.")
        else:
            self._hide_compat_notice()
            return
        self._compat_label.setText(text)
        self._compat_label.show()
        self._compat_button.setText(self.tr("Try Hardware Next Time"))
        self._compat_button.setVisible(flagged)
        self._refresh_notices()

    def _hide_compat_notice(self) -> None:
        self._compat_label.hide()
        self._compat_button.hide()
        self._refresh_notices()

    def _on_compat_button(self) -> None:
        """"Try Hardware Next Time": say what really happened to the flag."""
        if self.guard.try_hardware_next_time():
            self._compat_button.hide()
            self._compat_label.setText(self.tr(
                "Hardware rendering will be tried the next time the application starts."))
            self._compat_label.show()
            self._refresh_notices()
        else:  # the flag is still there (a folder that cannot be written): the button stays
            self._say_the_setting_was_not_changed()

    def _say_the_setting_was_not_changed(self) -> None:
        """One of the two switches could not write its file: say so in the strip (the
        log has why). The button that asked stays, so the user can try again."""
        self._compat_label.setText(self.tr(
            "The setting could not be changed. Details are in the log file."))
        self._compat_label.show()
        self._refresh_notices()

    def _on_message_button(self) -> None:
        pane = self._pane
        if pane is None:
            return
        if self._state is View3DState.FAILED:
            self._set_state(View3DState.NOT_STARTED)
            self._start_engine()
        elif self._state is View3DState.UNAVAILABLE:
            # What came of it is said in the strip, whose sentences wrap — never on the
            # button: a button cannot wrap, and a sentence on it made the pane as wide
            # as the sentence.
            if self.guard.use_software_next_time():
                pane.message_button.hide()
                # "Compatibility mode will be used …", with the way back beside it
                self._update_compat_notice()
            else:
                self._say_the_setting_was_not_changed()

    # ── teardown ─────────────────────────────────────────────────────────────

    def _close_host(self, host: EngineHost) -> None:
        try:
            host.close()
        except Exception as error:  # noqa: BLE001 - closing must never stop a shutdown
            _log_failure("3D workspace: the engine host did not close cleanly", error)

    def _stop_engine(self, *, keep_closed_dialog: bool = False) -> None:
        self._set_agent_preparing(False)   # #736: whatever ends the engine ends the notice
        # L6: a recording ends with its engine (#736: a closed tour dialog may stay)
        self._capture.set_enabled(False, keep_closed_dialog=keep_closed_dialog)
        self._unwire_selection()  # L1.8: walk mode ends, the canvas is let go
        self._unwire_analysis()   # L2: its timers and its sources
        self._camera_timer.stop()
        self._shadow_fit_timer.stop()
        self._shadows_fitted = False
        self._health_timer.stop()
        self._forge_timer.stop()
        if self._forge_worker is not None:
            self._forge_worker.shutdown()
            self._forge_worker = None
        self._drop_held_build()
        self._retired = 0  # the host goes, and what it cached with it
        self._retire_seen = 0
        self._notices.clear()  # … and whatever the status line said about it
        self._refresh_notices()
        look, self._look = self._look, None
        if look is not None:
            look.shutdown()
            look.deleteLater()
        controller, self._controller = self._controller, None
        if controller is not None:
            controller.shutdown()
            controller.deleteLater()
        host, self._host = self._host, None
        orbit, self._input = self._input, None
        if orbit is not None:
            orbit.deleteLater()
        if self._pane is not None:
            self._pane.drop_engine()
        if host is not None:
            self._close_host(host)
        self._living.unwire()  # L5: what the host was given goes; the look is gone first
        self._reset_action.setEnabled(False)

    def shutdown(self) -> None:
        """The main window is closing. Order: the pipeline stops, the pending start
        marker goes (a clean close is not a crash), the host destroys its Models
        and its window — while the main window still exists."""
        self.save_state()
        if self._guard is not None:
            self._guard.abandon()
        dialog, self._problems_dialog = self._problems_dialog, None
        if dialog is not None:
            dialog.close()
        self._capture.shutdown()   # a recording closes its file while the loop still runs
        self._stop_engine()
        if self._window_watched is not None:
            self._window_watched.removeEventFilter(self)
            self._window_watched = None

    def _set_state(self, state: View3DState) -> None:
        if state is not self._state:
            self._state = state
            self.view3d_state_changed.emit(state)

    # ── selection, the info card and walk mode (L1.8, ADR-060) ───────────────
    #
    # ONE selection: the canvas scene's. A click in the 3D view becomes a canvas
    # selection by the canvas's own rules (``selection_bridge``); the canvas's
    # ``selectionChanged`` becomes the ring in 3D (``Scene3DController.set_selection``
    # — a flag while 3D is hidden) and the info card below the view. Walk mode is a
    # second source for ``_apply_camera`` and nothing more: it never touches the orbit
    # camera, the plan or the undo stack.

    def _init_coordinators(self) -> None:
        self._legend = SunPathLegend(self)
        self._wipe_coordinator = WorkspaceWipeCoordinator(
            get_pane=lambda: self._pane,
            on_pane_showing=self._on_pane_showing,
        )
        self._walk_coordinator = WorkspaceWalkCoordinator(
            get_host=lambda: self._host,
            get_controller=lambda: self._controller,
            get_orbit=lambda: self._input,
            get_camera=lambda: self._camera,
            get_pane=lambda: self._pane,
            get_status_label=lambda: self._status_label,
            get_walk_action=lambda: getattr(self, "_walk_action", None),
            get_eye_height=lambda: getattr(self, "_eye_height", None),
            apply_camera=self._apply_camera,
            is_pane_showing=self._pane_is_showing,
            parent_widget=self,
        )
        self._selection_coordinator = WorkspaceSelectionCoordinator(
            get_scene=lambda: self._scene,
            get_controller=lambda: self._controller,
            get_clock=lambda: self._clock,
            get_location=lambda: self._location(),
            get_sun_heatmap=lambda: self._analysis_coordinator.sun_heatmap,
            find_item=self._find_item,
            is_chrome_visible=lambda: self._chrome_visible,
            is_pane_showing=self._pane_is_showing,
            schedule_xray=lambda: self._analysis_coordinator.schedule_xray(),
            get_probe_text=lambda: self._analysis_coordinator.probe_text(),
            on_walk_applied=lambda report: self._walk_coordinator.on_applied(report),
            on_walk_resume_pause=lambda showing: self._walk_coordinator.on_showing_changed(showing),
        )
        self._living = WorkspaceLivingCoordinator(
            get_host=lambda: self._host,
            get_look=lambda: self._look,
            get_records=lambda: self._controller.sync.records if self._controller else {},
            get_location=lambda: self._location(),
            parent=self,
            operate=self._run_operation,
        )
        self._living.forecast_wanted.connect(self.forecast_wanted)
        self._capture = WorkspaceCaptureCoordinator(
            get_host=lambda: self._host,
            get_controller=lambda: self._controller,
            get_look=lambda: self._look,
            get_clock=lambda: self._clock,
            get_camera=lambda: self._camera,
            get_camera_now=self._camera_now,
            forge_pending=self._forge_pending,
            is_pane_showing=self._pane_is_showing,
            view_state=lambda: self._state.value,
            serve_agent=self.serve_agent,
            agent_eyes=self._agent_eyes,
            agent_default_shot=self._agent_default_shot,
            agent_pictured=lambda: self._set_agent_preparing(False),
            ground_point=self._ground_point,
            fly_path=self._fly_path,
            flight_heights=self._flight_heights,
            is_walking=lambda: self.walking,
            default_path=lambda name: self.default_save_path(name),
            parent=self,
            aim_lamps=self._living.aim_lamps,   # a picture's own lamps (#687)
            operate=self._run_operation,
        )
        self._capture.photo_mode_changed.connect(self._on_photo_mode_changed)
        self._capture.tour_state_changed.connect(self._on_tour_state_changed)
        self._selection_coordinator.take_click = self._capture.take_click
        self._analysis_coordinator = WorkspaceAnalysisCoordinator(
            get_host=lambda: self._host,
            get_controller=lambda: self._controller,
            get_clock=lambda: self._clock,
            get_location=lambda: self._location(),
            get_north=lambda: self._north(),
            get_scene=lambda: self._scene,
            get_camera_now=self._camera_now,
            get_held_parts=lambda: self._walk_coordinator.held_parts(),
            wipe_coordinator=self._wipe_coordinator,
            update_legend=self._update_legend,
            refresh_card=self._refresh_card,
            say_notice=self._say,
            parent_widget=self,
            operate=self._run_operation,
            date_wanted=self.date_wanted.emit,
        )
        self._analysis_coordinator.take_ground_click = self._capture.take_ground_click

    def _on_photo_mode_changed(self, _on: bool = False) -> None:
        self._refresh_notices()
        self._apply_photo_preview()

    def _apply_photo_preview(self, host: Any = None) -> None:
        """#831: the photo panel is open - render the shown view at a 1080p-equivalent
        internal height so its ambient occlusion matches a 1080p save (ADR-072 decision 5).
        Only the owner's visible pane asks for it; an agent's unseen engine keeps its size."""
        target = self._host if host is None else host
        if target is None:
            return
        on = bool(self._capture.photo_mode and not self._agent_engine)
        try:
            target.set_photo_preview(on)
        except Exception as error:  # a dead host must not take the app down
            _LOG.debug("3D workspace: photo preview could not be set: %s", log_text(error),
                       exc_info=True)

    def _init_selection_and_walk(self) -> None:
        self._eye_height: float | None = None
        self._walk_action = bind_action(self.tr("&Walk"), op="set_3d_walk", parent=self)
        self._walk_action.setCheckable(True)
        self._walk_action.setStatusTip(self.tr("Walk through the garden at eye height"))
        self._walk_action.setToolTip(self.tr(
            "Walk through the garden at eye height (W A S D or the arrow keys walk, "
            "drag to look around, Shift runs, Esc leaves)"))
        bind_signal(self._walk_action.triggered, self._on_walk_action, op="set_3d_walk")
        self._walk_action.setEnabled(False)

    @property
    def capture(self) -> WorkspaceCaptureCoordinator:
        """Photo mode, the camera tours and the agent's pictures (L6)."""
        return self._capture

    def _fly_path(self, eyes: Any, heights_cm: Any = None) -> None:
        """A recording's flight (None after it): the plants' detail follows it, not the camera,
        and the recording waits for that (``ForgeWorker.fly_path``)."""
        worker = self._forge_worker
        if worker is None:
            return
        worker.fly_path(eyes, heights_cm=heights_cm)
        if worker.pending_count and self._engine_serving():
            self._forge_timer.start(10)

    def _flight_heights(self, spec: Any) -> dict[str, tuple[float, float]]:
        """The (shortest, tallest) height per plant over a tour's date range, frozen for
        its flight.

        A date tour regrows its plants under fixed eyes; the LOD must not follow that
        growth mid-recording (#1225 review). Only a date range can grow a plant - a time
        range or a held camera has fixed heights - and ``growth_heights_cm`` bounds every
        frame across both endpoints and any interior observation dates (#1309)."""
        date_range = getattr(spec, "date_range", None)
        if self._scene is None or date_range is None:
            return {}
        from .snapshot import growth_heights_cm

        start, end = date_range
        return growth_heights_cm(self._scene, start, end)

    def _agent_eyes(self, eyes: Any) -> None:
        """An agent's camera (None: the agent is done): plants near it may gain detail,
        none is made coarser (``ForgeWorker.agent_eyes``, #736)."""
        worker = self._forge_worker
        if worker is None:
            return
        worker.agent_eyes(eyes)
        if worker.pending_count and self._engine_serving():
            self._forge_timer.start(10)

    # ── an agent's pictures while only the plan is shown (#736) ──────────────

    def serve_agent(self) -> str | None:
        """An agent asks for a picture (ADR-034 addendum, #736). None when the pipeline
        runs for it: the owner's shown view, or an engine running UNSEEN. While only
        the plan is shown this starts that engine — the owner's mode, tab, camera and
        date stay as they are; the pane is not shown — or keeps the one that runs
        warm for ``AGENT_WARM_MS`` more. Else why not, a key of
        ``workspace_capture.BLOCKERS``: ``not_open`` (a minimised 3D window, no plan),
        ``unavailable`` (3D cannot run here) or ``hidden_view`` (the owner's own 3D view
        is hidden behind the plan with state a rebuild would lose)."""
        # the warm time runs from every request, shown view or not: it also ends what
        # an agent left behind in a shown view (its plants' detail, ``_end_agent_engine``)
        self._agent_warm_timer.start(AGENT_WARM_MS)
        if self._pane_is_showing():
            return None
        if self._mode is not WorkspaceMode.PLAN:
            return "not_open"   # 3D or Split in a minimised window, as before #736
        if self._state in (View3DState.UNAVAILABLE, View3DState.FAILED) or self._agent_unavailable:
            return "unavailable"
        if self._scene is None or self._clock is None:
            return "not_open"
        if self.engine_factory is quick3d_engine and _platform_draws_no_window():
            return "unavailable"   # the offscreen/minimal platform draws no 3D
        if self._host is not None and not self._agent_engine:
            # the owner's engine, hidden with its pane: a hidden window renders nothing
            # (measured, #736), so it gives way to an unseen one - unless the owner has
            # something in it a rebuild would lose. #1271: when it is up, the SAME engine
            # is handed over to unseen presentation instead of being torn down.
            if self._owner_has_3d_state():
                self._agent_warm_timer.stop()
                return "hidden_view"
            if (self._state is View3DState.RUNNING
                    and self._hand_over_owner_engine_to_agent()):
                return None
            if self._host is not None:
                # #1271 senior review P1: the hidden owner engine is still STARTING (or
                # the handover refused without touching it): end it so the unseen engine
                # below can start - it would otherwise wait on a hidden window forever.
                self._end_owner_engine_for_agent()
        if self._host is None:
            self._agent_engine = True
            if self._pane is None:
                self._build_pane()
            _LOG.info("3D workspace: starting an unseen engine for an agent's picture")
            self._set_agent_preparing(True)   # told BEFORE the work that may hold the window
            self._start_engine(unseen=True)
            if self._host is None:   # it could not start: the pane says why
                self._agent_engine = False
                self._agent_warm_timer.stop()
                self._set_agent_preparing(False)
                return "unavailable"
        return None

    def _set_agent_preparing(self, on: bool) -> None:
        """Tell the owner (or stop telling) that an agent's 3D picture is being prepared."""
        if on == self._agent_preparing:
            return
        self._agent_preparing = on
        self.agent_notice.emit(self.tr("An AI assistant is preparing a 3D picture…") if on else "")

    def _check_agent_ready(self) -> None:
        """The agent's engine is built (its picture can be taken): the notice goes."""
        if self._agent_preparing and self._capture.capture_blocker(for_agent=True) is None:
            self._set_agent_preparing(False)

    def _owner_has_3d_state(self) -> bool:
        """The owner is USING the hidden 3D view now (#736): a tour dialog open on screen
        or a recording, a sun sweep running, or a growth jump with its way back. What is
        only SET in it - photo mode, walking, a drape, the sun path, Cutaway, a closed
        tour dialog and its unsaved tour - is carried to the owner's next 3D view
        (``_carry_owner_state``) and does not stop an agent's picture."""
        return (self._capture.tour_dialog_in_use() or self._sweep_action.isChecked()
                or self._back_action.isEnabled())

    def _carry_owner_state(self) -> dict[str, Any]:
        """What the owner set in the 3D view that an engine swap would reset (#736, #1271):
        read through the data-driven carrier table so a new state cannot be read without a
        restore row."""
        carried: dict[str, Any] = {}
        for carrier in _OWNER_STATE_CARRIERS:
            carried.update(getattr(self, carrier.read)())
        return carried

    def _read_photo_carried(self) -> dict[str, Any]:
        return {"photo": self._capture.photo_mode}

    def _read_walk_carried(self) -> dict[str, Any]:
        walk = self._walk
        return {"walking": self.walking,
                # where the owner stood and looked: a new walk starts at the orbit target
                "walk_state": walk.state if walk is not None and walk.active else None}

    def _read_drape_carried(self) -> dict[str, Any]:
        analysis = self._analysis
        return {"drape": analysis.drape_mode if analysis is not None else DrapeMode.NONE}

    def _read_sun_path_carried(self) -> dict[str, Any]:
        return {"sun_path": self._sun_path_action.isChecked()}

    def _read_cutaway_carried(self) -> dict[str, Any]:
        return {"cutaway": self._cutaway_action.isChecked()}

    def _carried_photo_actions(self) -> list[QAction]:
        return [self._capture.photo_action]

    def _carried_walk_actions(self) -> list[QAction]:
        return [self._walk_action]

    def _carried_drape_actions(self) -> list[QAction]:
        return list(self._drape_actions.values())

    def _carried_sun_path_actions(self) -> list[QAction]:
        return [self._sun_path_action]

    def _carried_cutaway_actions(self) -> list[QAction]:
        return [self._cutaway_action]

    def _neutralise_photo_carried(self) -> None:
        if self._capture.photo_mode:
            self._capture.set_photo_mode(False)

    def _neutralise_walk_carried(self) -> None:
        if self.walking:
            self.set_walking(False)

    def _neutralise_drape_carried(self) -> None:
        analysis = self._analysis
        if analysis is not None and analysis.drape_mode is not DrapeMode.NONE:
            self.set_drape_mode(DrapeMode.NONE)

    def _neutralise_sun_path_carried(self) -> None:
        analysis = self._analysis
        if analysis is not None and self._sun_path_action.isChecked():
            self.set_sun_path_visible(False)

    def _neutralise_cutaway_carried(self) -> None:
        analysis = self._analysis
        if analysis is not None and self._cutaway_action.isChecked():
            self.set_cutaway(False)

    def _owner_state_action_accounting(self) -> dict[int, str]:
        """#1271: every checkable action of the 3D workspace and what an agent handover
        does about it (the drift guard in the integration tests): a carrier's first key
        (carried and neutralised by that carrier), ``refuses`` (work in use ->
        hidden_view in ``_owner_has_3d_state``), or ``kept`` (workspace mode, eye height,
        weather and life: not engine-only state, kept across the swap)."""
        accounting: dict[int, str] = {}
        for carrier in _OWNER_STATE_CARRIERS:
            for action in getattr(self, carrier.actions)():
                accounting[id(action)] = carrier.keys[0]
        accounting[id(self._sweep_action)] = "refuses"
        for action in self.eye_height_actions:
            accounting[id(action)] = "kept"
        for action in self.mode_actions():
            accounting[id(action)] = "kept"
        for action in (*self._living.actions.values(), self._living.life_action):
            accounting[id(action)] = "kept"
        return accounting

    def _apply_carried_owner_state(self, carried: Mapping[str, Any], when: str) -> None:
        """Restore one phase (``now`` or ``document``) of what was carried (#736, #1271)."""
        for carrier in _OWNER_STATE_CARRIERS:
            if carrier.when == when:
                getattr(self, carrier.restore)(carried)

    def _restore_owner_state(self) -> None:
        """The owner's own engine is up again: what was carried is set again (walking once
        the document is in the engine: ``_on_document_shown``)."""
        carried = self._carried
        if carried is None:
            return
        try:
            self._apply_carried_owner_state(carried, "now")
        except Exception as error:  # noqa: BLE001 - a setting that cannot come back is not a crash
            _log_failure("3D workspace: the owner's 3D settings could not be restored", error)

    def _restore_carried_document_state(self, carried: Mapping[str, Any]) -> None:
        try:
            self._apply_carried_owner_state(carried, "document")
        except Exception as error:  # a setting that cannot come back is not a crash
            _log_failure("3D workspace: the owner's carried walk could not be restored", error)

    def _restore_photo_carried(self, carried: Mapping[str, Any]) -> None:
        if carried["photo"]:
            self._capture.set_photo_mode(True)

    def _restore_walk_carried(self, carried: Mapping[str, Any]) -> None:
        if (carried["walking"] and self.set_walking(True)
                and carried["walk_state"] is not None):
            self._walk.place(carried["walk_state"])

    def _restore_drape_carried(self, carried: Mapping[str, Any]) -> None:
        if carried["drape"] is not DrapeMode.NONE:
            self.set_drape_mode(carried["drape"])

    def _restore_sun_path_carried(self, carried: Mapping[str, Any]) -> None:
        if carried["sun_path"]:
            self.set_sun_path_visible(True)

    def _restore_cutaway_carried(self, carried: Mapping[str, Any]) -> None:
        if carried["cutaway"]:
            self.set_cutaway(True)

    def _end_owner_engine_for_agent(self) -> None:
        carried = self._carry_owner_state()
        unconsumed = self._carried
        if unconsumed is not None and unconsumed["walking"] and not carried["walking"]:
            # the last swap's walk was not taken up yet (the owner left 3D again before the
            # document reached the engine): it is still the owner's walk (senior round 5)
            carried["walking"], carried["walk_state"] = True, unconsumed["walk_state"]
        self._carried = carried
        self._stop_engine(keep_closed_dialog=True)
        self._set_state(View3DState.NOT_STARTED)

    def _hand_over_owner_engine_to_agent(self) -> bool:
        """#1271: keep the owner's warm hidden engine and present it unseen for the agent
        instead of tearing it down and rebuilding. The owner's state is carried first and
        the shared engine is put into a neutral view (no walk, drape, sun path, Cutaway or
        photo mode) so the agent's picture is the plain view it would have got from a new
        unseen engine. False: nothing was changed in a way the caller cannot fall back
        from; ``True`` only when the engine now runs unseen for the agent."""
        host = self._host
        if host is None or self._controller is None:
            return False
        carried = self._carry_owner_state()
        unconsumed = self._carried
        if unconsumed is not None and unconsumed.get("walking") and not carried["walking"]:
            carried["walking"], carried["walk_state"] = True, unconsumed["walk_state"]
        self._carried = None   # neutralising below must not cancel the carried walk
        try:
            # #1271 senior review P1: one table for neutralisation too - each carrier
            # declares how its setting is turned off (no second hand-kept whitelist).
            for carrier in _OWNER_STATE_CARRIERS:
                getattr(self, carrier.neutralise)()
            pane = self._pane
            if pane is not None:
                pane.drop_engine()
            host.show_unseen()
        except Exception as error:  # an engine that cannot switch is rebuilt
            _log_failure("3D workspace: the owner's hidden engine could not be handed to the "
                         "agent", error)
            self._carried = carried
            self._stop_engine(keep_closed_dialog=True)
            self._set_state(View3DState.NOT_STARTED)
            return False
        self._carried = carried
        self._agent_engine = True
        self._set_agent_preparing(True)
        self._capture.set_enabled(False, keep_closed_dialog=True)
        self._reset_action.setEnabled(False)
        for action in (self._walk_action, *self._analysis_actions()):
            action.setEnabled(False)
        _LOG.info("3D workspace: taking over the owner's warm hidden engine for an agent")
        self._on_pane_showing(self._pane is not None and self._pane.isVisible())
        return True

    def _take_over_unseen_engine(self) -> bool:
        """#1271: the owner opened 3D while an unseen engine runs for an agent: show THAT
        engine in the pane (same host, scene, camera and date), bring the owner's carried
        state back and restore the owner's controls. False: the unseen engine was ended
        and the caller starts the owner's engine afresh."""
        host, controller, pane = self._host, self._controller, self._pane
        if host is None or controller is None or self._state is not View3DState.RUNNING:
            self._end_agent_engine()
            return False
        self._agent_warm_timer.stop()
        # #1271 senior review P1: the agent's camera may still hold plant detail
        # (``_agent_eyes`` stays set while warming up); the owner's engine is not its own
        self._agent_eyes(None)
        self._set_agent_preparing(False)
        try:
            container = host.container(pane)
        except Exception as error:  # fall back to a fresh owner engine
            _log_failure("3D workspace: the unseen engine could not be shown to the owner", error)
            self._end_agent_engine()
            return False
        self._agent_engine = False
        if pane is not None:
            pane.show_engine(container)
        self._capture.set_enabled(True)
        self._reset_action.setEnabled(True)
        for action in (self._walk_action, *self._analysis_actions()):
            action.setEnabled(True)
        self._sync_analysis_actions()
        if not self._framed_document:
            # the owner never framed this document in 3D: the view opens on the same
            # default side a fresh owner engine would open with. #1271 senior review P2:
            # the pane is shown after this call, so frame on the next event-loop turn
            # once it has laid out at the pane's aspect (not the unseen window's 64x64).
            QTimer.singleShot(0, lambda: self._frame_opening_after_takeover(host, controller))
        self._apply_camera()
        carried, self._carried = self._carried, None
        if carried is not None:
            try:
                self._apply_carried_owner_state(carried, "now")
            except Exception as error:  # a setting that cannot come back is not a crash
                _log_failure("3D workspace: the owner's 3D settings could not be restored", error)
            self._restore_carried_document_state(carried)
        _LOG.info("3D workspace: taking over the unseen engine for the owner's 3D view")
        return True

    def _frame_opening_after_takeover(
            self, host: Any, controller: Scene3DController | None) -> None:
        """Frame an owner's first 3D view after taking over an unseen engine, at the
        shown pane's aspect (#1271 senior review P2)."""
        if (controller is None or self._framed_document or self._agent_engine
                or self._host is not host or self._controller is not controller):
            return
        self._camera.frame(controller.plan_bounds(), self._aspect(), snap=True,
                           side=self._opening_side)
        self._framed_document = True
        self._apply_camera()

    def _end_agent_engine(self) -> None:
        """The agent's engine goes: its warm time is over, or the owner opens 3D. Never
        an engine the owner sees — that one only lets go of the plants' detail the agent's
        camera asked for (``ForgeWorker.agent_eyes``)."""
        self._agent_warm_timer.stop()
        if not self._agent_engine:
            self._agent_eyes(None)
            return
        _LOG.info("3D workspace: the agent's unseen engine is torn down")
        self._agent_engine = False
        self._set_agent_preparing(False)
        if self._host is not None or self._state is not View3DState.NOT_STARTED:
            self._stop_engine(keep_closed_dialog=True)
            if self._state is not View3DState.UNAVAILABLE:
                self._set_state(View3DState.NOT_STARTED)
            self.guard.abandon()   # an engine nobody saw leaves no start marker behind

    @property
    def agent_engine(self) -> bool:
        """An engine runs unseen for an agent (#736)."""
        return self._agent_engine and self._host is not None

    def _agent_default_shot(self, size: tuple[int, int]) -> Any:
        """The camera an agent's picture without a camera of its own is taken from: the
        owner's view — or, when the owner has not looked at this document in 3D yet,
        the view the owner WOULD get on opening 3D at the picture's aspect (#736). The
        session camera is never moved for it. None: the owner's camera as it is."""
        controller = self._controller
        if self._framed_document or controller is None:
            return None
        from open_garden_planner.core.scene3d.camera import opening_pose

        from .quick3d.shots import PerspectiveShot

        aspect = max(1e-3, float(size[0]) / max(1.0, float(size[1])))
        side = self._opening_side
        pose = (opening_pose(controller.plan_bounds(), aspect) if side is None else
                opening_pose(controller.plan_bounds(), aspect, yaw_deg=side[0], pitch_deg=side[1]))
        return PerspectiveShot(pose.eye, pose.target_scene, FOV_DEG)

    def _forge_pending(self) -> int:
        worker = self._forge_worker
        return int(worker.pending_count) if worker is not None else 0

    #: Where a save dialog of the 3D view starts: the main window's rule (``connect_plan``'s
    #: caller replaces it); a bare file name in the working folder until then.
    default_save_path: Callable[[str], str] = staticmethod(lambda name: name)

    def _on_walk_action(self, checked: bool = False) -> None:
        self._run_operation("set_3d_walk", on=bool(checked))
        self._walk_action.setChecked(self.walking)   # a refusal leaves walking as it was

    @property
    def walk_action(self) -> QAction:
        """The checkable "Walk" action (the 3D pane's strip shows it)."""
        return self._walk_action

    @property
    def walk(self) -> Any:
        """Walk mode's state — None until walk mode was first entered."""
        return self._walk_coordinator.walk

    @property
    def _walk(self) -> Any:
        return self._walk_coordinator.walk

    @_walk.setter
    def _walk(self, value: Any) -> None:
        self._walk_coordinator.walk = value

    @property
    def walking(self) -> bool:
        return self._walk is not None and self._walk.active

    @property
    def walk_pending(self) -> bool:
        """True while a carried walk is waiting for ``_on_document_shown`` (#1061)."""
        return bool(self._carried is not None and self._carried.get("walking"))

    @property
    def info_card(self) -> View3DInfoCard | None:
        """The info card (None until the 3D pane was first asked for)."""
        return self._selection_coordinator.card

    @property
    def _card(self) -> View3DInfoCard | None:
        return self._selection_coordinator.card

    @property
    def _card_slot(self) -> View3DCardSlot | None:
        return self._selection_coordinator.card_slot

    @property
    def analysis(self) -> AnalysisController | None:
        """The analysis of the running engine (None before 3D was first opened)."""
        return self._analysis_coordinator.analysis

    @property
    def _analysis(self) -> AnalysisController | None:
        return self._analysis_coordinator.analysis

    @_analysis.setter
    def _analysis(self, value: Any) -> None:
        self._analysis_coordinator._analysis = value

    @property
    def growth(self) -> GrowthJump | None:
        return self._analysis_coordinator.growth

    @property
    def _jump(self) -> GrowthJump | None:
        return self._analysis_coordinator.growth

    @property
    def drape_actions(self) -> dict[Any, QAction]:
        return self._analysis_coordinator.drape_actions

    @property
    def _drape_actions(self) -> dict[Any, QAction]:
        return self._analysis_coordinator.drape_actions

    @property
    def sun_path_action(self) -> QAction:
        return self._analysis_coordinator.sun_path_action

    @property
    def _sun_path_action(self) -> QAction:
        return self._analysis_coordinator.sun_path_action

    @property
    def sweep_action(self) -> QAction:
        return self._analysis_coordinator.sweep_action

    @property
    def _sweep_action(self) -> QAction:
        return self._analysis_coordinator.sweep_action

    @property
    def cutaway_action(self) -> QAction:
        return self._analysis_coordinator.cutaway_action

    @property
    def _cutaway_action(self) -> QAction:
        return self._analysis_coordinator.cutaway_action

    @property
    def jump_actions(self) -> dict[int, QAction]:
        return self._analysis_coordinator.jump_actions

    @property
    def _jump_actions(self) -> dict[int, QAction]:
        return self._analysis_coordinator.jump_actions

    @property
    def back_action(self) -> QAction:
        return self._analysis_coordinator.back_action

    @property
    def _back_action(self) -> QAction:
        return self._analysis_coordinator.back_action

    @property
    def wipe(self) -> Any:
        return self._wipe_coordinator.wipe

    @property
    def _wipe(self) -> Any:
        return self._wipe_coordinator.wipe

    @property
    def _sun_heatmap(self) -> Any:
        return self._analysis_coordinator.sun_heatmap

    @property
    def _shadow_source(self) -> Any:
        return self._analysis_coordinator.shadow_source

    @property
    def _sun_hours(self) -> Any:
        return self._analysis_coordinator.sun_hours

    def _on_units_changed(self) -> None:
        self._refresh_card()
        people = (self.tr("Adult"), self.tr("Smaller adult"), self.tr("Child"))
        for who, action in zip(people, self.eye_height_actions, strict=False):
            action.setText(self.tr("{who} – {height}").format(who=who, height=length_text(action.data())))

    def _build_walk_controls(self, pane: _Pane3D) -> None:
        from open_garden_planner.core.measurements import format_length
        from open_garden_planner.core.scene3d.walk import EYE_HEIGHTS_CM

        strip = pane.strip_layout
        self._walk_button = QToolButton(pane.strip)
        self._walk_button.setDefaultAction(self._walk_action)
        self._walk_button.setAutoRaise(True)
        self._walk_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._walk_button.setToolButtonStyle(
            Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        menu = QMenu(self._walk_button)
        menu.addSection(self.tr("Eye height while walking"))
        group = QActionGroup(menu)
        group.setExclusive(True)
        people = (self.tr("Adult"), self.tr("Smaller adult"), self.tr("Child"))
        self._eye_actions: list[QAction] = []
        for who, height in zip(people, EYE_HEIGHTS_CM, strict=True):
            action = bind_action(
                self.tr("{who} – {height}").format(who=who, height=format_length(height)),
                op="set_3d_walk", parent=menu,
                triggered=lambda _checked=False, cm=height: self._on_eye_height_action(cm))
            action.setCheckable(True)
            action.setData(height)
            group.addAction(action)
            menu.addAction(action)
            self._eye_actions.append(action)
        self._eye_actions[EYE_HEIGHTS_CM.index(self._eye_height or EYE_HEIGHTS_CM[0])].setChecked(True)
        self._walk_button.setMenu(menu)
        self._walk_button.setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup)
        strip.addWidget(self._walk_button)

    @property
    def eye_height_actions(self) -> list[QAction]:
        return list(getattr(self, "_eye_actions", ()))

    @property
    def eye_height_cm(self) -> float:
        """The walking eye height, cm: the one chosen, or the adult's until one is."""
        from open_garden_planner.core.scene3d.walk import EYE_HEIGHTS_CM

        return float(self._eye_height or EYE_HEIGHTS_CM[0])

    def _on_eye_height_action(self, height_cm: float) -> None:
        self._run_operation(
            "set_3d_walk",
            on=self.walking,
            eye_height_cm=float(height_cm),
            preserve_pending_walk=True,
        )
        for action in self.eye_height_actions:   # a refusal leaves the height as it was
            action.setChecked(action.data() == self.eye_height_cm)

    def set_eye_height(self, height_cm: float) -> None:
        from open_garden_planner.core.scene3d.walk import EYE_HEIGHTS_CM

        if height_cm not in EYE_HEIGHTS_CM:
            raise ValueError(f"an eye height is one of {EYE_HEIGHTS_CM}, got {height_cm!r}")
        self._eye_height = float(height_cm)
        for action in self.eye_height_actions:
            action.setChecked(action.data() == height_cm)
        walk = self._walk_coordinator.walk
        if walk is not None:
            walk.set_eye_height(float(height_cm))

    def _build_card(self, pane: _Pane3D) -> None:
        from .info_card import View3DCardSlot

        slot = View3DCardSlot(pane)
        slot.card.show_in_plan.connect(self.show_in_plan)
        slot.hide()
        layout = pane.layout()
        if layout is not None:
            layout.addWidget(slot)
        pane.showing_changed.connect(self._on_showing_for_selection)
        self._selection_coordinator.setup_card_slot(slot)

    def _wire_selection(self, host: EngineHost, orbit: OrbitInput,
                        controller: Scene3DController) -> None:
        self._selection_coordinator.wire(host, orbit, controller)
        self._walk_action.setEnabled(True)

    def _unwire_selection(self) -> None:
        self._walk_coordinator.unwire()
        self._selection_coordinator.unwire()
        self._walk_action.setEnabled(False)

    def _on_canvas_selection(self) -> None:
        self._selection_coordinator.on_canvas_selection()

    def _on_picked(self, hit: object, modifiers: object) -> None:
        self._selection_coordinator.on_picked(hit, modifiers)

    def show_in_plan(self, item_id: str) -> None:
        if self._mode is WorkspaceMode.VIEW3D:
            self.set_mode(WorkspaceMode.SPLIT)
        item = self._find_item(item_id)
        center_on = getattr(self._canvas, "centerOn", None)
        if item is not None and callable(center_on) and self._canvas.isVisible():
            center_on(item)

    def _on_showing_for_selection(self, showing: bool) -> None:
        self._selection_coordinator.on_showing_changed(showing)

    def _on_applied_for_selection(self, report: TickReport) -> None:
        self._selection_coordinator.on_applied(report)

    def _refresh_card(self) -> None:
        self._selection_coordinator.refresh_card()

    def _selection_hint(self) -> str:
        return self._selection_coordinator.selection_hint()

    def _card_subject(self) -> CardSubject | None:
        return self._selection_coordinator.card_subject()

    def _card_facts(self, item: Any, record: Any, plan_date: Any) -> Any:
        return self._selection_coordinator.card_facts(item, record, plan_date)

    def _has_model(self, item_id: str) -> bool:
        return self._selection_coordinator.has_model(item_id)

    def set_walking(self, on: bool) -> bool:
        if not on and self._carried is not None:
            # #1061: cancelling Walk during the build hold clears any carried walk.
            self._carried["walking"] = False
            self._carried["walk_state"] = None
        return self._walk_coordinator.set_walking(on)

    def _take_focus(self, host: EngineHost) -> None:
        self._walk_coordinator._take_focus(host)

    def _give_focus_back(self) -> None:
        self._walk_coordinator._give_focus_back()

    def _after_walk_change(self) -> None:
        self._apply_camera()

    def _walk_world(self) -> Any:
        return self._walk_coordinator.walk_world()

    def _held_parts(self) -> Callable[[Any], tuple[Any, ...]]:
        return self._walk_coordinator.held_parts()

    def _init_analysis(self) -> None:
        pass  # Initialized in _init_coordinators

    def _analysis_actions(self) -> list[QAction]:
        return self._analysis_coordinator.analysis_actions()

    def connect_analysis(self, shadows: ShadowsSource | None = None,
                         heatmap: HeatmapSource | None = None,
                         sun_hours: SunHoursSource | None = None) -> None:
        """The 2D analysis the 3D view lays on its ground (L2): the shadow overlay's
        controller, the heatmap's controller and the shared Hours of Sun
        (``ui.live_sun_map.LiveSunMap``: its switch, its signal, whether its map is
        current). Kept for every engine this workspace builds."""
        self._analysis_coordinator.connect_sources(shadows, heatmap, sun_hours)

    def _build_analysis_controls(self, pane: _Pane3D) -> None:
        self._analysis_coordinator.build_controls(pane)

    def _build_legend(self, pane: _Pane3D) -> None:
        pane.notice_layout.addWidget(self._legend)

    def legend_text(self) -> str:
        """What the legend says ("" while it is hidden) — the tests' read."""
        return self._legend.legend_text()

    def _update_legend(self) -> None:
        self._legend.update_legend(self.analysis, self._chrome_visible)
        self._refresh_notices()

    def _wire_analysis(self, host: EngineHost, orbit: OrbitInput,
                       controller: Scene3DController) -> None:
        self._analysis_coordinator.wire(host, orbit, controller)
        analysis = self._analysis_coordinator.analysis
        if analysis is not None:
            analysis.changed.connect(self._drape_changed)   # L5: the weather pauses
        self._drape_changed()

    def _drape_changed(self) -> None:
        """L5: while an Analyze drape lies on the ground the weather pauses, so the
        drape's colours read as its legend's (``LookController.set_analysing``)."""
        analysis = self._analysis_coordinator.analysis
        self._living.set_analysing(analysis is not None
                                   and analysis.drape_mode is not DrapeMode.NONE)

    def _unwire_analysis(self) -> None:
        analysis = self._analysis_coordinator.analysis
        if analysis is not None:
            # its shutdown stops a sweep and says so: that must not reach a look and a
            # host being torn down (senior review of L5)
            with contextlib.suppress(TypeError, RuntimeError):
                analysis.changed.disconnect(self._drape_changed)
        self._analysis_coordinator.unwire()

    def _analysis_document_changed(self) -> None:
        self._analysis_coordinator.on_document_changed()

    def _sync_analysis_actions(self) -> None:
        self._analysis_coordinator.sync_actions()

    def set_drape_mode(self, mode: Any) -> None:
        self._analysis_coordinator.set_drape_mode(mode)

    def set_sun_path_visible(self, visible: bool) -> None:
        self._analysis_coordinator.set_sun_path_visible(visible)

    def set_sweeping(self, on: bool) -> bool:
        return self._analysis_coordinator.set_sweeping(on)

    def set_cutaway(self, on: bool) -> None:
        self._analysis_coordinator.set_cutaway(on)

    def jump_years(self, years: int) -> None:
        self._analysis_coordinator.jump_years(years)

    def growth_back(self) -> None:
        self._analysis_coordinator.growth_back()

    def _on_applied_for_analysis(self, report: TickReport) -> None:
        self._analysis_coordinator.on_applied(report)

    def _ground_point(self, x: float, y: float) -> tuple[float, float, float] | None:
        return self._analysis_coordinator.focus_point(x, y)

    def _on_ground_clicked(self, x: float, y: float) -> None:
        self._analysis_coordinator.on_ground_clicked(x, y)

    def _probe_text(self) -> str:
        return self._analysis_coordinator.probe_text()

    def _schedule_xray(self) -> None:
        self._analysis_coordinator.schedule_xray()

    def _run_xray(self) -> None:
        self._analysis_coordinator.run_xray()

    def _wipe_shown(self) -> bool:
        return self._wipe_coordinator.is_shown()

    def _show_wipe(self, before: Any, after: Any, from_day: Any, to_day: Any) -> None:
        self._wipe_coordinator.show_pair(before, after, from_day, to_day)

    def close_wipe(self) -> None:
        self._wipe_coordinator.close_wipe()

