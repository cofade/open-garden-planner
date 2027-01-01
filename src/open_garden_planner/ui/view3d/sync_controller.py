"""The 3D sync pipeline's controller (Phase 17 L1.3, ADR-060). Engine-free.

    scene.plan_changed / date_changed ─► dirty ─► tick ─►
        snapshot_records(scene, clock.plan_date) ─► SceneSync.apply(records, sun, ground) ─► sink
    scene.changed (a repaint nobody announced) ─► quiet for NET_QUIET_MS ─► the same pass, once

One QObject per main window. It owns a ``SceneSync`` and an ``EngineSink`` it was
handed (``Quick3DSink`` in the app, ``RecordingSink`` in the tests — the seam),
listens to the canvas scene and the one ``SimClock``, and turns "the plan
changed" into at most ONE pipeline pass per event-loop turn.

WHAT STARTS A PASS (ADR-060 decision 5). A whole-plan snapshot is O(total
vertices) even when every record is cached, and ``QGraphicsScene.changed`` fires
for every REPAINT: a hover, a selection, a tool's preview under the mouse, the
sun's shadow while the time slider moves or "Animate" runs. So ``changed`` starts
no pass. Two layers instead:

- **the fast path — what is announced.** The scene keeps a PLAN REVISION that
  moves exactly when plan content changed (``CanvasScene.plan_changed``: an item
  added, removed, moved, turned, shown, hidden, restacked; a command executed,
  undone or redone; a layer; the canvas size; and ``note_plan_changed()`` for a
  writer that goes round all of those). A revision that moved marks the records
  dirty AT ONCE: the pass runs with the next turn of the event loop.
- **the net — what is not.** A ``changed`` that no announcement explains (the
  revision did not move since the ``changed`` before it) snapshots nothing; it
  (re)starts ONE single-shot timer, ``NET_QUIET_MS``. When the scene has been
  quiet for that long, ONE reconciliation pass runs after a short settle
  (``NET_SETTLE_MS``: the quiet time can pass while the 2D side holds the GUI
  thread, and a repaint from before that block is still queued — a repaint in the
  settle restarts the quiet time). It normally finds nothing.
  If it finds a difference, an edit path is missing its announcement: the pass
  applies it — so no edit stays out of 3D for much longer than the quiet time,
  whatever wrote it — counts it (``unannounced_changes``) and logs one DEBUG line
  with the kinds that differed. No ``changed``, no timer: an idle scene costs
  nothing. A scene that is NEVER quiet (the sun animated for minutes) is
  reconciled every ``NET_MAX_WAIT_S`` all the same. The timer runs only while 3D
  is visible; a repaint while it is hidden leaves a flag, and coming back starts
  the timer once.

The rules it enforces:

- **Paused while 3D is hidden.** ``set_active(False)`` leaves flags and nothing
  else: no snapshot, no diff, no sink call, no timer. ``set_active(True)`` runs
  one catch-up pass if the plan, the date or the light changed — a plain
  ``apply`` of the current snapshot, which ``SceneSync`` guarantees equals a
  from-scratch apply — and starts the net's timer once if all that happened was
  a repaint.
- **One tick, one transaction.** Records, sun and ground travel in one
  ``sync.apply`` (L1.1). A time-of-day change is LIGHT ONLY: one ``set_sun``, no
  snapshot (the plan did not change). A date change regrows the plants: a tick.
  Writes that arrive faster than ticks coalesce in the flags — an animated date
  never queues more than one pending regrow. And a date that keeps changing (an
  arrow key held in the date field) regrows at most once per ``DATE_REGROW_MIN_MS``
  — the first change at once, the last one when the interval is over — while the
  light follows every step (DATE PLAYBACK, #531, L1.9).
- **A snapshot only on a change of the plan, or once after a quiet time — never
  on a timer that spins, and never per repaint** (above).
- **A document change is not a reset.** A new or opened plan is just another
  snapshot; ``apply`` removes what is gone. ``SceneSync.reset()`` is RECOVERY:
  after a sink call raised or the sync is poisoned, the controller resets and
  applies once more, logs it, and never lets the error reach the event loop. If
  that fails too it gives up for this tick (``failed``).
- **A pass that keeps failing is tried again when something changed, and says so
  once.** The next change of the plan, of the date or of the light tries again; a
  mere repaint does not (the net stands down while a pass is owed). The log gets
  ONE ERROR line per distinct failure of an outage — the same failure again is a
  DEBUG line — and the next pass that goes through, with the ground it left
  finished, ends the outage. A given-up controller is ``idle``: nothing runs
  before a change asks.
- **What 3D could not build is reported, not hidden.** ``skipped`` (the record
  layer refused an item: ``SkipReason``) and ``failures`` (a builder raised) are
  kept from the last tick; ``problems_changed`` fires when they change.

THE READ IS SLICED (#452). A whole-plan read used to be one block: the first build of
a 160-polygon plan held the GUI thread for 4.0 s, a 110-story fence plan for 12.6 s.
``snapshot_steps`` yields before every item, and this controller drives it
``CAPTURE_SLICE_MS`` at a time between turns of the event loop (``_capture_slice``);
the slice that finds the read finished applies it. The records are the SAME records —
no budget across the plan, every item is read, and one item's record still depends on
its own item alone. A change that lands while the read runs does not restart it (a
drag would starve the read forever): the pass applies the coherent earlier snapshot,
an item deleted since is dropped, and the read the change leaves owed follows at once.
A document change, a reset, hiding 3D or shutdown DROP the read instead — a new plan
must never be assembled from the old plan's items.

THE GEOMETRY LANE (#452). Builders are the other half: a 160-bed plan spends about two
seconds in them. A pass whose changed items hold ``PREPARE_OFF_THREAD_VERTICES`` vertices
or more hands those records to one worker (``SceneSync.prepare``: the same builder
path, no sink), and applies its answer through ``SceneSync.apply(prepared=...)`` when
the poll finds it (``_check_prepared``). One flight at a time; a newer pass waits in
``_flight_pending`` and replaces the one waiting — a busy plan is prepared for where it
IS. Nothing else changes: the diff, the transaction, the refusals, the recovery and the
ground are the same, and a small edit (below the threshold) is built in its own pass.

THE GROUND (L1.5, §8.29.5). A ``ground_baker`` handed to the constructor goes
into the ``SceneSync``: every pass's ``apply`` bakes the plan's flat surfaces
into ground tiles with the SAME diff the builders run from and the set of items
a builder made a solid for — in the same transaction. A baker stops at its time
budget (10 ms) and leaves tiles PENDING (``SceneSync.ground_pending``); then
the controller owes a GROUND PASS — ``SceneSync.continue_ground()``: one bake,
no snapshot, no diff, no builder — scheduled exactly like any other pass (the
posted event of ``_schedule``; measured on the offscreen and on the Windows
platform: a chain of such events leaves a due timer its turn after one slice),
paused while 3D is hidden, and preempted by an edit (a records pass continues
the ground itself). A ground pass is a pass: ``applied`` carries its report
(``TickReport.ground_pass``). A ground pass that FAILS (the sink raised) is
recovered by a full pass — once between two changes of the plan
(``GROUND_RECOVERIES``); when it fails again the controller gives up until the
next change, like any pass that cannot be rebuilt: rebuilding paints the first
slice again, which goes through, and the next ground pass fails again — measured
as a busy loop of 2,308 ground passes in 3 s (review 3). What the bake could not
do reaches the problems list (``ground_problems``: items whose paint failed —
shown, cut off, so not counted in ``problem_count`` — tiles that hold less than
the plan, tiles that could not be painted, a bake that raised, ground work given
up); a document change drops the baker's tiles with the other memories of a plan
(a new plan must not show the old one's ground while its own is painted). A
re-baked tile is a new Model, but tile Models are NOT counted in
``TickReport.retired``: they need no cache release (measured: twenty cycles of
new tile Models stay flat without one), and the bake must not make releases more
frequent — EVERY cache release leaves about half of the same-size tile textures
it finds cached behind in Qt Quick 3D 6.11.0, re-baked or not (#532:
``QSSGBufferManager::clear()`` skips entries of a ``QHash`` it erases from while
it iterates; §8.29.5 limit 11 has the exposure: up to ~42 MB per release for the
largest ground). The bake paints images, never the scene: it moves no plan
revision and causes no repaint, so the net never sees it.
``set_ground_stage(stage)`` — the function that sizes each tick's ``GroundSpec``,
``stage(previous, records, width_cm, depth_cm)``, default the bare plan
rectangle, contained when it raises — stays; with a baker the stage's rectangle
is what the tiles are laid on.

NO PASS TAKES A FRAME. This module never asks the engine for one (it has only the
sink), and the workspace keeps the same rule for the host: a readback renders a
frame that is never presented (ADR-060 decision 17). A view that presents nothing
is not held back either — the pass applies, and Qt draws when it draws.

GUI thread only. No Qt Quick import: this module runs in the GPU-less tier.
"""

from __future__ import annotations

import contextlib
import logging
import math
import time
from collections.abc import Callable, Generator, Iterable, Mapping
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, replace
from datetime import date
from typing import TYPE_CHECKING, Any, Final

from PyQt6.QtCore import QCoreApplication, QEvent, QObject, Qt, QTimer, pyqtSignal
from PyQt6.QtWidgets import QGraphicsScene

from open_garden_planner.core.plain_text import log_text
from open_garden_planner.core.plant_art import PLANT_KINDS
from open_garden_planner.core.scene3d import (
    BuilderRegistry,
    BuildFailure,
    EngineSink,
    GroundSpec,
    Params,
    ParamValue,
    Record,
    SceneDiff,
    SceneSync,
    SunState,
)
from open_garden_planner.core.scene3d.camera import Bounds
from open_garden_planner.core.scene3d.context import (
    CONTEXT_PARAMS,
    MAX_PLAN_BLADES,
    context_params_for,
    without_lawn_blades,
)
from open_garden_planner.core.scene3d.mesh import MeshPart
from open_garden_planner.core.scene3d.record import (
    PARAM_LAWN_BLADES,
    PARAM_LAWN_CUTOUTS,
    lawn_blade_share,
)
from open_garden_planner.core.scene3d.scene_diff import diff
from open_garden_planner.core.sim_clock import SimChange, SimClock
from open_garden_planner.core.solar import plan_place
from open_garden_planner.core.surroundings import Surroundings
from open_garden_planner.ui.sim_clock_subscription import connect_qobject

from .snapshot import SkippedItem, snapshot_steps

if TYPE_CHECKING:
    from .ground_bake import GroundBaker

_LOG: Final = logging.getLogger(__name__)

#: How long a change waits for its pass: 0 = the next turn of the event loop (a posted
#: event, so every change signal of one turn shares one snapshot); a positive value
#: is a timer of that interval.
TICK_MS: Final = 0
_PASS_EVENT: Final = QEvent.Type(QEvent.registerEventType())
#: The catch-up pass after 3D became visible waits this long, so that the pane (and
#: its "building" note) is painted before a first build that can take a second.
CATCH_UP_MS: Final = 25
#: THE CAPTURE (#452): a whole-plan read runs in slices of this long, one item per
#: step, between turns of the event loop (``snapshot_steps``). A plan of 160 items of
#: 1,000 vertices took 4.0 s in one block before; the same work in 4 ms slices leaves
#: the window responsive while it runs. Not a "budget across the plan": every item is
#: still read, and a record still depends on its item alone.
CAPTURE_SLICE_MS: Final = 4.0
#: THE GEOMETRY LANE (#452). Meshes of changed items are built on a worker thread
#: when the work is at least this many outline vertices: 20,000 is about 20 ms
#: measured on the dev box, and a build below it is applied by the pass itself (a
#: thread hop would only make an edit later). A first build of 160 beds of 1,000
#: vertices is 160,000: two seconds that used to hold the GUI thread.
PREPARE_OFF_THREAD_VERTICES: Final = 20_000
#: Contextual relief cut-out vertices (``params["lawn_cutouts"]``) are not outline
#: vertices, but every one of them can be clipped once per ridge strip, so their
#: work multiplies by the strip count (3D-003 round 3: 96 nested masks on a
#: 129 x 30 m court rebuilt synchronously for 5.4 s with four outline vertices).
#: A court just over a metre tall already has ten 13 cm strips, so 2,000 cut-out
#: vertices times ten strips exceeds the 20,000-vertex synchronous budget above.
PREPARE_OFF_THREAD_CUTOUT_VERTICES: Final = 2_000
#: How often the lane's answer is looked for (the future's own signal would need a
#: cross-thread connection; a poll of one flight at 10 ms costs nothing).
PREPARE_POLL_MS: Final = 10
#: THE NET's quiet time (module docstring): a repaint that no announcement explains
#: is looked at once the scene has been quiet for this long. Twice the sun
#: animation's tick (200 ms, ``ui/widgets/sun_sim_toolbar``) on purpose: while
#: "Animate" runs, the shadows repaint every tick, and a quiet time below that
#: would reconcile between two ticks — a snapshot per tick, the very cost this
#: exists to avoid (pinned). It is also the longest an UNANNOUNCED edit stays out
#: of 3D once the canvas is still.
NET_QUIET_MS: Final = 400
#: … and a scene that is never still for that long is reconciled this often anyway.
NET_MAX_WAIT_S: Final = 5.0
#: The net's SETTLE time (#452 CI): a quiet timer that fires proves only that the GUI
#: thread is alive NOW — the quiet time may have elapsed while the 2D side held the
#: thread for a second, and a repaint from before that block is still in the queue.
#: Firing then reconciles a preview that changed nothing (and on a slow machine that
#: is a whole-plan read right after a freeze). So the timer's fire starts this short
#: settle timer instead: a repaint arriving before it fires restarts the quiet time as
#: usual, and only a real quiet settles into the pass. The net's latency grows by this
#: much; ``NET_MAX_WAIT_S`` still forces a pass in a scene that never quiets.
NET_SETTLE_MS: Final = 50
#: DATE PLAYBACK (L1.9, #531). A plan date that keeps changing — an arrow key held in
#: the toolbar's date field steps it about 30 times a second — regrows the dated
#: plants at most once per this interval: the first change at once, the last one
#: when the interval is over (if the date is not the one the last pass read). Every
#: step still moves the light (a light-only pass, no snapshot). Why: a regrowth pass
#: reads the whole plan and rebuilds every dated plant on the GUI thread. Memory no
#: longer argues for the interval - a regrowth keeps every Model and reloads it in
#: place (#531), and a regrowth of the same plants keeps nothing measurable (#1013,
#: ADR-069 addendum 4) - but the pass's time does: with no interval the 20-tree gate
#: managed about five steps a second where the key repeats thirty (§8.29.9). A
#: recorded tour paces its own dates, one per frame, and switches it off
#: (``pace_regrowth``).
DATE_REGROW_MIN_MS: Final = 500
#: SEASON PLAYBACK (#531). A lawn's colour follows the plan date on a four-day grid, and
#: a re-coloured lawn is re-baked: every tile under it is a new Model with a new picture,
#: and each Model Qt Quick 3D destroys keeps memory (#531, #532). A held arrow key re-baked
#: a whole lawn twice a second and grew the process by about 60 MB a minute (measured on
#: the RTX 4070, the food-forest example). While the date keeps changing - a change within
#: ``SEASON_REST_MS`` of the one before - the lawns keep the colour of the date they
#: last showed, and take the plan date's when the date has rested that long, or when
#: they have shown the old one ``SEASON_MAX_HOLD_MS``. A single pick of a date applies at once.
SEASON_REST_MS: Final = 800
SEASON_MAX_HOLD_MS: Final = 10000
#: CONTEXT PLAYBACK (L4, #388). A drag over a lawn changes the lawn's cut-outs (the
#: other items' outlines in its frame: ``core.scene3d.context``) at every step, and a
#: changed cut-out rebuilds the lawn's blades — up to 36,000, a re-mask and an upload,
#: and a destroyed Model Qt Quick 3D keeps 15 to 20 kB of (#531). A change of a
#: record's ``CONTEXT_PARAMS`` alone is applied at most once per this interval: the
#: first at once, the last when the interval is over (one trailing pass) — unless the
#: plan's blade budget needs a held lawn's smaller share at once (``_hold_context``).
#: Everything else of the record — a dragged lawn's own move — is applied at every
#: step. Before, a drag measured 30 lawn rebuilds in 30 steps.
CONTEXT_REBUILD_MIN_MS: Final = 400
#: How many distinct failures of one outage are remembered (and so logged at ERROR
#: once each); a failure beyond that is a DEBUG line.
_MAX_FAILURES_REMEMBERED: Final = 32
#: How many full rebuilds a failing GROUND pass may cause between two changes. The
#: next ground failure gives up until the next change: a ground that fails the same way
#: every time would otherwise rebuild the scene, paint its first slice, fail again …
#: — a busy loop on the GUI thread (review 3: 2,308 ground passes in 3 s).
GROUND_RECOVERIES: Final = 1
_GROUND_FAILED: Final = "painting the 3D ground failed"
#: How many rounds of "a cooperative read, then the read a change during it owed"
#: ``flush`` finishes in one call: a capped loop, so a caller that keeps changing the
#: scene from a signal cannot spin here.
_MAX_FLUSH_ROUNDS: Final = 4
#: The sun without a garden location — the documented fallback of FR-SUN-06 (the
#: shipped 3D view's): a southern midday sun.
NO_LOCATION_SUN: Final = SunState(elevation_deg=50.0, azimuth_deg=180.0)

LocationProvider = Callable[[], Mapping[str, Any] | None]
#: The plan's north orientation in degrees clockwise from plan-up (#663).
NorthProvider = Callable[[], float]
#: ``stage(previous_records, records, width_cm, depth_cm) -> GroundSpec`` (module docstring).
GroundStage = Callable[[Mapping[str, Record], Mapping[str, Record], float, float], GroundSpec]


def _kinds(changes: SceneDiff) -> str:
    """What differed, for one log line: counts by kind — never an id or a name."""
    parts = [f"{name} {len(ids)}" for name, ids in (
        ("added", changes.added), ("removed", changes.removed), ("geometry", changes.geometry),
        ("transform", changes.transform), ("material", changes.material)) if ids]
    if changes.reordered:
        parts.append("reordered")
    return ", ".join(parts)


def holdable_context(before: Record, record: Record) -> set[str]:
    """The context keys to hold from ``before``.

    Both directions are held (a key that appears or disappears is throttled too — the
    existing wiggle-at-the-edge test pins that), except a mask when the record's own
    solid changed: a raised lawn lowered onto a terrace would otherwise keep its old
    mask for an interval and grow blades through the newly relevant covering (4th
    review of #1046).
    """
    common = set(context_params_for(before) & context_params_for(record))
    if before.height_cm != record.height_cm:
        common.discard(PARAM_LAWN_CUTOUTS)
    return common


def _context_of(record: Record) -> dict[str, ParamValue]:
    """A record's context params (``core.scene3d.context.CONTEXT_PARAMS``)."""
    return {key: value for key, value in record.params.items() if key in CONTEXT_PARAMS}


def _fits_the_blade_budget(records: Mapping[str, Record],
                           held: Mapping[str, Mapping[str, ParamValue]]) -> bool:
    """Whether the lawns of ``records`` stay within ``MAX_PLAN_BLADES`` with the params
    of ``held`` in place of their own: a lawn is a record with a share. A lawn whose held
    params carried none would take its own count and never fits — a guard, as a held
    record keeps its context's params (``_hold_context``)."""
    total = 0
    for item_id, record in records.items():
        if lawn_blade_share(record.params) is None:   # no lawn of this plan
            continue
        share = lawn_blade_share(held[item_id]) if item_id in held else lawn_blade_share(record.params)
        if share is None:
            return False
        total += share
    return total <= MAX_PLAN_BLADES


def plain_ground(_previous: Mapping[str, Record], _records: Mapping[str, Record],
                 width_cm: float, depth_cm: float) -> GroundSpec:
    """The default ground stage: the bare plan rectangle (L1.5 replaces it)."""
    return GroundSpec(width_cm, depth_cm)


@dataclass(frozen=True, slots=True)
class TickReport:
    """One pipeline pass that reached ``SceneSync`` — what ``applied`` carries."""

    #: The diff of the records (empty for a light-only pass).
    changes: SceneDiff
    #: False for a light-only pass (a time-of-day change): no snapshot was taken.
    snapshot: bool
    records: int
    snapshot_ms: float
    apply_ms: float
    #: True when this pass had to reset the sync first (a sink failure before it).
    recovered: bool = False
    #: Items whose engine Models were DESTROYED since the pass before — the sink's
    #: own ``items_retired`` delta (#1014): a removed item, a replaced geometry that
    #: left an old Model untaken, and everything a reset cleared. Qt keeps graphics
    #: state for every Model it once drew until it is told to let go; the workspace
    #: counts the same counter to know when (ADR-060).
    retired: int = 0
    #: True for THE NET's pass: no announcement asked for it, the scene had been
    #: quiet for ``NET_QUIET_MS`` after a repaint. ``changes`` is empty then unless
    #: an edit path forgot to announce itself (``Scene3DController.unannounced_changes``).
    reconciled: bool = False
    #: True for a GROUND pass (module docstring): pending ground tiles painted, no
    #: snapshot, no records — ``changes`` is empty and ``snapshot`` False.
    ground_pass: bool = False
    #: The plan date its records were read at (#1225 review round 10): a report emitted
    #: after a newer read started still names its own pass's date.
    pass_date: date | None = None
    #: The read serial of the snapshot this report applied (#1225 review round 12): the
    #: capture ends a tour's flight only when no newer read is in progress.
    serial: int = 0

    @property
    def total_ms(self) -> float:
        return self.snapshot_ms + self.apply_ms


@dataclass(frozen=True, slots=True)
class _Ticket:
    """A pass whose records are read and whose geometry may be built off the GUI
    thread (#452): everything the apply needs, so the pass finishes when the lane
    answers — or is dropped when the plan moved on meanwhile."""

    #: The records to apply (the context hold applied).
    records: dict[str, Record]
    #: … as read, for a rebuild from scratch (nothing held back).
    snapshot: dict[str, Record]
    sun: SunState
    width: float
    depth: float
    skipped: tuple[SkippedItem, ...]
    snapshot_ms: float
    #: ``_capture_epoch`` when the READ started: a different one at apply time means
    #: the plan changed while its records were read or its geometry built.
    epoch: int
    #: ``_light_epoch`` when the sun was taken: a different one at apply time means a
    #: light-only change came meanwhile, and its sun is the one to send.
    light_epoch: int
    reconciling: bool
    #: The items whose geometry this pass must build (the diff's added + geometry).
    build_ids: tuple[str, ...]
    #: The diff the ticket was made from ? ``apply`` would compute the same one, so
    #: the pass hands its own in and pays for it once (#452).
    changes: SceneDiff
    #: The plan date the records were READ at (#1225 review round 10).
    pass_date: date | None = None
    #: A monotonic read serial (#1225 review round 11): once a newer snapshot applied,
    #: an older ticket still in the geometry lane is dropped instead of rewinding the
    #: scene under the owner's restored date.
    serial: int = 0

def _outline_vertices(record: Record) -> int:
    """How many vertices a record's outline holds — the work its builder pays first."""
    return (sum(len(ring) for ring in record.footprints)
            + sum(len(hole) for holes in record.holes for hole in holes))


def _cutout_vertices(record: Record) -> int:
    """Contextual relief cut-out vertices the outline count misses (3D-003).

    The relief builders clip every ridge strip against these masks, so their work
    is this count times the strip count; the lane decision uses it beside
    ``_outline_vertices`` (``PREPARE_OFF_THREAD_CUTOUT_VERTICES``).
    """
    value = record.params.get(PARAM_LAWN_CUTOUTS)
    if not isinstance(value, tuple):
        return 0
    return sum(len(ring) for ring in value if isinstance(ring, tuple))


@dataclass(frozen=True, slots=True)
class GroundProblems:
    """What the ground bake could not do, as of the last pass — plain data for the
    problems list (``problems_dialog.problems_of``)."""

    #: Items whose paint raised: ``(item id, kind, error type, message)``. They lie on
    #: the ground cut off where they failed (``GroundBaker.failures``) — SHOWN, so they
    #: are not counted among the objects 3D does not show; they make the ground
    #: ``incomplete``, and the problems list names each.
    items: tuple[tuple[str, str, str, str], ...] = ()
    #: Ground tiles that hold fewer surfaces than the plan puts there — the smallest
    #: are left out (``GroundBaker.capped``).
    capped_tiles: int = 0
    #: Ground tiles that could not be painted at all: they show an older picture
    #: (``GroundBaker.tile_failures``).
    failed_tiles: int = 0
    #: The whole bake raised: ``(error type, message)``; the ground shown is older
    #: (``SceneSync.ground_failure``).
    failure: tuple[str, str] | None = None
    #: The ground passes were given up until the next change — a ground pass failed
    #: again after the rebuild it caused: ``(error type, message)`` of that failure.
    unfinished: tuple[str, str] | None = None

    @property
    def incomplete(self) -> bool:
        """The ground shows less than the plan somewhere: an item cut off, a tile
        capped or not painted, a bake that raised, ground work given up."""
        return bool(self.items or self.capped_tiles or self.failed_tiles
                    or self.failure is not None or self.unfinished is not None)


class Scene3DController(QObject):
    """Keeps an ``EngineSink`` in step with the canvas scene (module docstring)."""

    #: A pass reached the sync: ``TickReport``.
    applied = pyqtSignal(object)
    #: ``skipped`` / ``failures`` differ from the pass before.
    problems_changed = pyqtSignal()
    #: The first pass of a document (first open, new, open, recovery load) is in the
    #: sink: the workspace frames the camera — once.
    document_shown = pyqtSignal()
    #: A pass failed even after a reset; the text is for the log and a notice.
    failed = pyqtSignal(str)
    #: A cooperative whole-plan read (#452) started (True) or ended (False). The
    #: workspace shows its translated "updating" note only while a read outlasts the
    #: notice's wait: a capture of a small plan must not flicker the status line.
    capturing_changed = pyqtSignal(bool)
    #: The sink was reset — a fresh engine, a recovery after a sink failure, or a
    #: document switch. Whatever was built for the old scene is stale: the workspace
    #: drops the Plant Forge queue here, or a completion lands on a cleared sink
    #: (``replace_geometry(): unknown item``) and its retry livelocks (#718).
    scene_reset = pyqtSignal()

    _lawn_blades = True

    def set_lawn_blades(self, enabled: bool) -> None:
        """Build lawn blades only while the active preset draws them (#607)."""
        if enabled != self._lawn_blades:
            self._lawn_blades = enabled
            self._context_at = -math.inf  # a preset step applies its new geometry at once
            self.mark_dirty()

    def __init__(self, scene: QGraphicsScene, clock: SimClock, location: LocationProvider,
                 sink: EngineSink, registry: BuilderRegistry | None = None, *,
                 parent: QObject | None = None, tick_ms: int = TICK_MS,
                 quiet_ms: int | None = None, ground_baker: GroundBaker | None = None,
                 north: NorthProvider | None = None) -> None:
        """``scene``: the canvas scene. A ``CanvasScene`` announces its plan's
        changes (``plan_changed``); any other ``QGraphicsScene`` announces nothing
        and is kept in step by the net alone — after its quiet time, never at once.
        ``quiet_ms``: the net's quiet time (default ``NET_QUIET_MS``).
        ``ground_baker``: paints the plan's flat surfaces into the ground (module
        docstring); without one the plan ground is bare."""
        super().__init__(parent)
        if registry is None:
            from open_garden_planner.core.scene3d.builders import production_registry

            registry = production_registry()
        self._scene = scene
        self._clock = clock
        self._location = location
        self._north = north or (lambda: 0.0)
        self._baker = ground_baker
        self._sync = SceneSync(sink, registry, ground_baker=ground_baker)
        self._ground_stage: GroundStage = plain_ground
        self._plant_preparer: (
            Callable[[Mapping[str, Record], tuple[str, ...]], dict[str, tuple[MeshPart, ...]]] | None
        ) = None
        self._active = False
        self._records_dirty = True   # nothing was ever applied
        self._sun_dirty = True
        self._ground_owed = False    # ground tiles are pending: a ground pass is owed
        self._ground_problems = GroundProblems()
        #: Rebuilds caused by failed ground passes since the last change, and what ended
        #: the ground work when one more failed (``GROUND_RECOVERIES``).
        self._ground_recoveries = 0
        self._ground_unfinished: tuple[str, str] | None = None
        #: A pass was given up (``_give_up``) and no change came since: nothing is on
        #: its way, though the records are dirty (``idle``).
        self._given_up = False
        self._document_pending = True  # the first pass shows a document
        #: THE CAPTURE (#452): the whole-plan read in progress (``snapshot_steps``),
        #: the plan epoch it started at, and the date/skips it reads for. One at a
        #: time; a document change, a reset, hiding 3D or closing drop it.
        self._capture: Generator[int, None, dict[str, Record]] | None = None
        self._capture_epoch = 0
        self._capture_date: date | None = None
        self._capture_skipped: list[SkippedItem] = []
        self._capture_started = 0.0
        self._capture_reconciling = False
        #: The plan's epoch: every announced change of the plan moves it. A read or a
        #: build that outlived one is stale (``_apply_ticket``).
        self._plan_epoch = 0
        #: The LIGHT's epoch: a sun-only change moves it, so a ticket built before it
        #: does not put the old sun back (``_apply_ticket``).
        self._light_epoch = 0
        #: Instrument: slices of cooperative whole-plan reads (#452).
        self.capture_slices = 0
        # THE GEOMETRY LANE (#452): one worker, one flight at a time; a newer pass
        # waits in ``_flight_pending`` (coalesced, the latest read wins).
        self._lane: ThreadPoolExecutor | None = ThreadPoolExecutor(
            max_workers=1, thread_name_prefix="scene3d-prepare")
        self._flight: tuple[Future[dict[str, tuple[MeshPart, ...]]], _Ticket] | None = None
        self._flight_pending: _Ticket | None = None
        self._prepared_timer = QTimer(self)
        self._prepared_timer.setSingleShot(True)
        self._prepared_timer.timeout.connect(self._check_prepared)
        #: Instrument: passes whose geometry was built on the lane.
        self.prepared_count = 0
        self._skipped: tuple[SkippedItem, ...] = ()
        self._failures: dict[str, BuildFailure] = {}
        self._last_error: str | None = None
        self._retired_seen = sink.items_retired  # the sink's counter as of the last report (#1014)
        #: Failures of the current outage that were logged at ERROR already, and
        #: whether the work that is running has failed at anything — a records or a
        #: light pass and the ground passes that continue it (module docstring).
        self._failures_logged: set[tuple[str, str, str]] = set()
        self._failed_in_pass = False
        #: Instruments (the gates read them): whole-plan snapshots taken, passes that
        #: called ``SceneSync.apply``, light-only passes, recoveries, the last pass …
        self.snapshot_count = 0
        self.apply_count = 0
        self.light_count = 0
        self.recovery_count = 0
        self.last_tick: TickReport | None = None
        #: The last FULL records snapshot applied (#1225 review round 11): a light, ground
        #: or selection pass may overwrite ``last_tick`` and must not hide it.
        self.last_snapshot_tick: TickReport | None = None
        #: A monotonic read serial; a ticket older than the last applied one is dropped.
        self._snapshot_serial = 0
        self._last_applied_serial = 0
        #: (L1.8) the canvas selection changed since the engine was last told — a flag
        #: of its own, beside ``dirty``: a selection owes no build and no notice.
        self._selection_dirty = False
        #: Passes that sent ONLY the selection ring (an instrument, like the others).
        self.selection_count = 0
        #: … the net's passes, and how many of them found a difference: an edit path
        #: that changed the plan without announcing it. 0 on a healthy app — every
        #: edit path is pinned to announce itself — and the number a missing
        #: announcement shows up as.
        self.reconcile_count = 0
        self.unannounced_changes = 0
        #: … and the GROUND passes (pending tiles painted; no snapshot).
        self.ground_count = 0
        self._tick_ms = tick_ms
        self._posted = False  # a pass event is in the queue
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._tick)
        # THE NET: one single-shot timer, (re)started by a repaint nobody announced
        self._quiet_ms = NET_QUIET_MS if quiet_ms is None else quiet_ms
        self._net = QTimer(self)
        self._net.setSingleShot(True)
        self._net.timeout.connect(self._net_quiet)
        self._net_settle = QTimer(self)
        self._net_settle.setSingleShot(True)
        self._net_settle.timeout.connect(self._reconcile)
        self._net_since = 0.0     # when the timer was first started in this run of repaints
        self._net_forced = False  # this fire is the NET_MAX_WAIT_S bound: no settle
        self._net_owed = False    # a repaint arrived while 3D was hidden
        # DATE PLAYBACK (#531): when the date last asked for a regrowth, the date the
        # last records pass read, and the one timer that books the trailing regrowth
        self._regrown_at = -math.inf
        self._pass_date: date | None = None
        self._date_timer = QTimer(self)
        self._date_timer.setSingleShot(True)
        self._date_timer.timeout.connect(self._regrow_if_the_date_moved)
        #: Date changes that did not regrow at once (an instrument).
        self.date_deferrals = 0
        # SEASON PLAYBACK (#531): the date the lawns' colours show, since when, when the
        # date last changed, whether it keeps changing, and the timer of the trailing pass
        self._season_date: date | None = None
        self._season_at = -math.inf
        self._date_changed_at = -math.inf
        self._date_moving = False
        self._season_timer = QTimer(self)
        self._season_timer.setSingleShot(True)
        self._season_timer.setTimerType(Qt.TimerType.PreciseTimer)   # a coarse early fire re-holds
        self._season_timer.timeout.connect(self.mark_dirty)
        self._season_held = False   # the pass being read shows an earlier date's lawns
        #: Passes that kept the lawns' colour of an earlier date (an instrument).
        self.season_deferrals = 0
        #: False: the lawns always show the plan date's colour. A caller that needs every
        #: picture exact (a tour being recorded, ``workspace_capture``) switches the hold off.
        self.hold_season = True
        #: False: every date change regrows at once, with no ``DATE_REGROW_MIN_MS``
        #: interval. A caller that moves the date only after the last one was shown - a
        #: tour being recorded (``workspace_capture``, #804) - switches it off, so each
        #: frame's plants grow to the frame's date without waiting out the interval.
        self.pace_regrowth = True
        # CONTEXT PLAYBACK (#388): when context params were last applied, and the one
        # timer that books the trailing pass of a change held back
        self._context_at = -math.inf
        self._context_timer = QTimer(self)
        self._context_timer.setSingleShot(True)
        self._context_timer.timeout.connect(self.mark_dirty)
        #: Passes that held a change of context params back (an instrument; a pass
        #: whose apply fails and is rebuilt from scratch applies it unheld after all).
        self.context_deferrals = 0
        self._revision_at_changed = self._revision()
        announced = getattr(scene, "plan_changed", None)  # a CanvasScene has it
        if announced is not None:
            announced.connect(self._on_plan_changed)
        scene.changed.connect(self._on_scene_changed)
        scene.sceneRectChanged.connect(self._on_rect_changed)
        connect_qobject(clock.date_changed, self._on_date_changed)
        connect_qobject(clock.instant_changed, self._on_instant_changed)

    # ── reads ────────────────────────────────────────────────────────────────

    @property
    def sync(self) -> SceneSync:
        return self._sync

    @property
    def active(self) -> bool:
        return self._active

    @property
    def dirty(self) -> bool:
        """Something changed that the sink has not been told — or the read that would
        tell it, or the geometry it builds, is still running (#452)."""
        return (self._records_dirty or self._sun_dirty or self._capture is not None
                or self._flight is not None or self._flight_pending is not None)

    @property
    def capturing(self) -> bool:
        """A cooperative whole-plan read is in progress (#452)."""
        return self._capture is not None

    @property
    def idle(self) -> bool:
        """Nothing is on its way: no pass owed, none posted, the net's quiet timer is
        not running, no regrowth of a date is booked and no lawn is held back from the plan
        date's colour (SEASON PLAYBACK). (An instrument for tests and
        gates; a paused controller with a flag set is not idle. One that gave a pass up
        is, until the next change: its records are dirty, but nothing runs before a
        change asks.)"""
        with contextlib.suppress(RuntimeError):  # the #230 teardown guard
            owed = (self.dirty or self._ground_owed or self._selection_dirty) and not self._given_up
            return not (owed or self._posted or self._net_owed
                        or self._timer.isActive() or self._net.isActive()
                        or self._net_settle.isActive()
                        or self._date_timer.isActive() or self._season_timer.isActive()
                        or self._context_timer.isActive())
        return True

    @property
    def ground_owed(self) -> bool:
        """Ground tiles are pending: a ground pass will run (module docstring)."""
        return self._ground_owed

    @property
    def ground_problems(self) -> GroundProblems:
        """What the ground bake could not do, as of the last pass."""
        return self._ground_problems

    @property
    def skipped(self) -> tuple[SkippedItem, ...]:
        """Items the record layer left out of the last snapshot, and why."""
        return self._skipped

    @property
    def failures(self) -> Mapping[str, BuildFailure]:
        """Items whose builder failed, as of the last pass."""
        return dict(self._failures)

    @property
    def problem_count(self) -> int:
        """Items 3D does not show: refused, or a builder failed. (An item whose paint
        on the ground failed IS shown, cut off — that, and every other place where the
        ground holds less than the plan, is ``ground_problems.incomplete``.)"""
        return len(self._skipped) + len(self._failures)

    @property
    def pass_date(self) -> date | None:
        """The plan date the last records pass read (None before the first): the
        growth jump's after-picture waits for the pass that read ITS date (L2.3). The lawns
        of that pass may show an earlier date's colour (``season_date``, SEASON PLAYBACK)."""
        return self._pass_date

    @property
    def snapshot_serial(self) -> int:
        """The serial of the newest snapshot read (#1225 review round 12): a report with a
        smaller serial has a newer read on its way and must not end a tour's flight."""
        return self._snapshot_serial

    @property
    def last_error(self) -> str | None:
        """Why the last pass was given up; None once a pass went through."""
        return self._last_error

    def plan_size(self) -> tuple[float, float]:
        """The plan rectangle's width (east) and depth (north), cm — what the analysis
        overlays of L2 lie on."""
        return self._plan_size()

    def plan_bounds(self) -> Bounds:
        """The plan rectangle and the highest thing standing on it (applied records)."""
        width, depth = self._plan_size()
        top = 0.0
        for record in self._sync.records.values():
            if record.height_cm is not None:
                top = max(top, record.transform.base_cm + record.height_cm)
        return Bounds.of_plan(width, depth, top)

    # ── control ──────────────────────────────────────────────────────────────

    def set_active(self, active: bool) -> None:
        """3D became visible (True) or hidden (False). Hidden: flags only."""
        if active == self._active:
            return
        self._active = active
        if not active:
            # a read that was running is dropped: it holds the scene's items, and
            # coming back reads the plan again — a whole pass, not a net look
            if self._capture is not None:
                self._abandon_capture()
                self._records_dirty = True
            if self._flight is not None or self._flight_pending is not None:
                self._drop_flight()
                self._records_dirty = True
            with contextlib.suppress(RuntimeError):  # the #230 teardown guard
                self._timer.stop()
                if self._net.isActive() or self._net_settle.isActive():
                    self._net.stop()
                    self._net_settle.stop()
                    self._net_owed = True  # looked at when 3D comes back
                if self._date_timer.isActive():
                    self._date_timer.stop()
                    self._records_dirty = True  # the catch-up pass reads the date
                if self._context_timer.isActive():
                    self._context_timer.stop()
                    self._records_dirty = True  # the catch-up pass applies what was held
                if self._season_timer.isActive():
                    self._season_timer.stop()
                    self._records_dirty = True  # ... and the lawns' colour of the date
            return
        if self.dirty or self._selection_dirty:
            self._schedule(max(self._tick_ms, CATCH_UP_MS))  # … and that pass reads everything
        elif self._ground_owed:
            self._schedule(self._tick_ms)  # the ground goes on where it stopped
        if self._net_owed and not self.dirty:
            # (a ring-only or a ground pass reads no plan: the net is still owed)
            self._arm_net()

    def mark_dirty(self) -> None:
        """The plan changed, or may have: a pass with the next turn of the event loop.

        The slot of the scene's ``plan_changed``, and the call for whoever knows of a
        change no signal carries (a ground stage with work left). NOT for a repaint:
        ``QGraphicsScene.changed`` goes to the net (module docstring)."""
        self._records_dirty = True
        self._change_came(plan=True)
        self._schedule(self._tick_ms)

    def refresh_sun(self, *_arguments: object) -> None:
        """The garden's location changed: the light follows; the plan did not change."""
        self._sun_dirty = True
        self._change_came(plan=False)
        self._schedule(self._tick_ms)

    def document_changed(self) -> None:
        """A new, opened or recovered plan replaced the scene's content.

        Not a reset: the next pass is a plain apply of the new snapshot. What it
        does: drop what 3D remembers of the old plan, mark the records dirty, and
        announce the new document once it is in the sink (``document_shown`` — the
        camera frames it).
        """
        self._drop_plan_memories()
        self._document_pending = True
        self.mark_dirty()

    def set_selection(self, ids: Iterable[str]) -> None:
        """The canvas selection changed (L1.8, ADR-060): the ids of the selected items.

        The sync REMEMBERS them at once and calls nothing (``SceneSync.select``); the
        ring that shows them goes to the engine with the next pass — in the pass's
        own transaction when records changed too (a selected item that moves takes
        its ring along), else in one of its own, which touches no model. While 3D
        is hidden this is a flag: the ring is part of the catch-up pass.
        """
        self._sync.select(ids)
        self._selection_dirty = True
        self._schedule(self._tick_ms)

    def set_ground_stage(self, stage: GroundStage | None) -> None:
        """Install the function that makes each tick's ``GroundSpec`` (L1.5's baker);
        None restores the bare rectangle. The next pass re-sends the ground."""
        self._ground_stage = stage if stage is not None else plain_ground
        self.mark_dirty()

    def set_plant_preparer(
        self,
        preparer: Callable[[Mapping[str, Record], tuple[str, ...]], dict[str, tuple[MeshPart, ...]]] | None,
    ) -> None:
        """Register a callback that supplies forged plant meshes before ``SceneSync.apply`` (#995)."""
        self._plant_preparer = preparer

    def reset(self) -> None:
        """The ENGINE's scene was rebuilt (a fresh host): forget what was sent; the
        next pass sends everything again. Contained like any sink failure.

        The Models the rebuild destroys are the sink's business: its ``clear()``
        counts the items it held, and the next pass reports the jump (#1014)."""
        try:
            self._sync.reset()
        except Exception as error:  # noqa: BLE001 - a dead engine must not take the app down
            self._log_failure("reset failed; the next pass tries again", error)
        self._abandon_capture()  # the rebuilt engine reads the plan again anyway
        self._drop_flight()
        self._records_dirty = self._sun_dirty = True
        self._change_came(plan=True)
        self._schedule(self._tick_ms)
        self.scene_reset.emit()

    def flush(self) -> None:
        """Run a pending pass now (tests, and a caller that needs the scene current).

        A cooperative read in progress is finished HERE, in one call: the slices exist
        for the event loop, not for a caller that returns only when the scene is in."""
        with contextlib.suppress(RuntimeError):
            self._timer.stop()
            self._prepared_timer.stop()
        self._tick()
        # a cooperative read the tick started (and the read a change during it owed)
        # is finished HERE, in this call: the slices exist for the event loop, not for
        # a caller that returns only when the scene is in. So is a geometry lane's
        # build — ``wait=True`` blocks on it instead of polling.
        for _ in range(_MAX_FLUSH_ROUNDS):
            while self._capture is not None:
                self._capture_slice(synchronous=True)
            if self._flight is not None:
                self._check_prepared(wait=True)
            elif self._records_dirty:
                self._tick()
            else:
                break
        if self._records_dirty or self._flight is not None:
            # the cap was reached with work still owed: book it, do not leave the scene
            # silently behind the plan (a caller may flush again, or the loop runs it)
            self._schedule(0)
        # a slice may have left its follow-up event in the queue; its work is done
        # here, so it must not keep the controller "not idle" for a turn nobody needs
        self._posted = False

    def shutdown(self) -> None:
        """Stop for good (the 3D view closes, or the main window does). The sink is
        not touched; what 3D remembers of the plan is dropped — a closed view keeps
        no plan's worth of memory alive."""
        self._drop_plan_memories()
        self._active = False
        self._net_owed = False
        self._drop_flight()  # a build still running finishes; its answer is dropped
        if self._lane is not None:
            self._lane.shutdown(wait=False, cancel_futures=True)
            self._lane = None
        with contextlib.suppress(RuntimeError):
            self._timer.stop()
            self._net.stop()
            self._net_settle.stop()
            self._date_timer.stop()
            self._prepared_timer.stop()
        scene = self._scene
        connections: list[tuple[Any, Callable[..., None]]] = [
            (scene.changed, self._on_scene_changed),
            (scene.sceneRectChanged, self._on_rect_changed)]
        announced = getattr(scene, "plan_changed", None)
        if announced is not None:
            connections.append((announced, self._on_plan_changed))
        for signal, slot in connections:
            with contextlib.suppress(RuntimeError, TypeError):
                signal.disconnect(slot)

    # ── internals ────────────────────────────────────────────────────────────

    def _drop_plan_memories(self) -> None:
        """Everything the pipeline keeps PER PLAN goes — on a document change and when
        the 3D view closes. ONE place, so that a new memory is one line here.

        Both memories would otherwise outlive their plan: what a snapshot asks for
        is never dropped while snapshots go on, and with the view closed none runs
        (the contract story measured about 30 MB for a large plan's outlines)."""
        from open_garden_planner.core.scene3d.builders.plants import clear_shape_cache
        from open_garden_planner.core.scene3d.builders.surfaces import clear_lawn_cache

        from .snapshot import clear_outline_cache

        self._abandon_capture()  # a read of the old plan must never reach the new one
        self._drop_flight()      # — and neither may a build of it
        clear_shape_cache()    # the plant builder's shapes
        clear_lawn_cache()     # the lawns' blades (L4)
        clear_outline_cache()  # the record layer's outlines: regions, cuts, ring facts
        if self._baker is not None:
            # the ground's tiles: a new plan must not show the old one's ground as
            # pending tiles while its own is painted (bare until it is)
            self._baker.clear()
        self._ground_owed = False
        # CONTEXT PLAYBACK belongs to the plan: a new one is applied as it is
        self._context_at = -math.inf
        with contextlib.suppress(RuntimeError):  # the #230 teardown guard
            self._context_timer.stop()
        # SEASON PLAYBACK belongs to the plan too: a new one shows its own date's lawns
        self._season_date = None
        with contextlib.suppress(RuntimeError):
            self._season_timer.stop()

    def _change_came(self, *, plan: bool) -> None:
        """A change arrived. A pass that was given up is tried again (``idle``); a
        change of the PLAN (or a reset) also gives the ground its rebuild again and
        ends a ground that was given up (``GROUND_RECOVERIES``) — a change of the light
        does not: the sun animated over a ground that keeps failing must not rebuild
        the scene on every step."""
        self._given_up = False
        if not plan:
            self._light_epoch += 1  # a ticket built before this line sends the new sun
        if plan:
            self._plan_epoch += 1  # a read that outlives this line is stale (#452)
            self._ground_recoveries = 0
            self._ground_unfinished = None

    def _schedule(self, delay_ms: int) -> None:
        if not self._active:
            return  # paused: the flag is all that happens
        with contextlib.suppress(RuntimeError):  # the #230 teardown guard
            if self._timer.isActive() or self._posted:
                return  # a pass is on its way already: this change rides with it
            if delay_ms > 0:
                self._timer.start(delay_ms)
            else:
                # "The next turn of the event loop" as a POSTED EVENT, not a timer of
                # interval zero: posted events are delivered before the timers that are
                # due, and a zero timer waits behind the 2D side's debounced work
                # (spacing, companions, the minimap) — measured on the large bench
                # plan: 5 % of the passes started more than 228 ms late (ADR-060).
                # NORMAL priority (postEvent's default), on purpose: the scene's own
                # queued ``changed`` for the same edit was posted first and is delivered
                # first, so the undo stack's signal and the scene's share ONE pass. (At
                # high priority the pass ran before it, and ``changed`` then cost a
                # second snapshot.)
                self._posted = True
                QCoreApplication.postEvent(self, QEvent(_PASS_EVENT))

    def event(self, event: QEvent | None) -> bool:
        if event is not None and event.type() == _PASS_EVENT:
            self._posted = False
            self._tick()
            return True
        return super().event(event)

    def _revision(self) -> int | None:
        """The scene's plan revision; None for a scene that keeps none."""
        revision = getattr(self._scene, "plan_revision", None)
        return revision if isinstance(revision, int) else None

    def _expire_explanation(self) -> None:
        """From now on only a new announcement explains a repaint (``_pass_records``)."""
        with contextlib.suppress(RuntimeError):  # the #230 teardown guard
            self._revision_at_changed = self._revision()

    def _on_plan_changed(self, _revision: int = 0) -> None:
        self.mark_dirty()  # the fast path: the plan's content changed, and says so

    def _on_rect_changed(self, *_rect: object) -> None:
        self.mark_dirty()  # the scene's own rectangle moved: the ground follows

    def _on_scene_changed(self, *regions: object) -> None:
        """Something was REPAINTED. That is no reason for a pass (module docstring):
        a repaint that an announcement explains is left alone, any other one is
        looked at once — when the scene has been quiet for a while.

        A ``changed`` with an EMPTY list reports no repaint: it is Qt's echo of one
        already reported. With a listener on ``changed`` an item's ``update()`` is
        emitted at once from the dirty-item pass, and the queued ``_q_emitUpdated``
        that the same update had asked for arrives after it and finds nothing left
        (measured: every ``item.update()`` gave ``changed([rect])`` then
        ``changed([])``). Taken as a repaint, the echo of an ANNOUNCED write whose
        repaint lands after its pass — the Properties panel repaints, then nudges —
        was "unexplained" and cost a second whole-plan snapshot a quiet time later,
        finding nothing."""
        if regions and isinstance(regions[0], list) and not regions[0]:
            return
        revision = self._revision()
        explained = revision != self._revision_at_changed  # a scene without one: never
        self._revision_at_changed = revision
        if explained or self._records_dirty:
            return  # announced — or a pass is owed anyway, and that pass reads everything
        if not self._active:
            self._net_owed = True  # paused: a flag is all that happens
            return
        self._arm_net()

    def _arm_net(self) -> None:
        """(Re)start the quiet timer — and bound the wait in a scene that is never
        quiet: after ``NET_MAX_WAIT_S`` of repaints the pass runs with the next turn.

        A repaint also ENDS a settle that was running (#452): the scene it was waiting
        to see quiet has just painted, so the whole quiet time starts again."""
        self._net_owed = False
        with contextlib.suppress(RuntimeError):  # the #230 teardown guard
            self._net_settle.stop()
        now = time.monotonic()
        with contextlib.suppress(RuntimeError):  # the #230 teardown guard
            if not self._net.isActive():
                self._net_since = now
            waited_out = now - self._net_since >= NET_MAX_WAIT_S
            self._net_forced = waited_out
            self._net.start(0 if waited_out else self._quiet_ms)

    def _net_quiet(self) -> None:
        """The net's quiet time elapsed. That is not proof the scene was still: a GUI
        thread blocked by the 2D side lets the quiet time pass, and the repaint from
        before the block is still queued (``NET_SETTLE_MS``). Start the settle timer;
        a repaint before it fires restarts the quiet time (``_arm_net``)."""
        if self._net_forced:
            self._net_forced = False
            self._reconcile()  # the NET_MAX_WAIT_S bound: a busy scene has no quiet
            return
        if not self._active or self._records_dirty:
            return
        if self._capture is not None:
            self._net_owed = True  # a read is running: look again when it ends
            return
        self._net_settle.start(NET_SETTLE_MS)

    def _reconcile(self) -> None:
        """THE NET's pass: the scene was repainted, nobody announced a change, and it
        has stayed quiet through the settle time. Read the plan once and apply what
        differs (normally nothing)."""
        if not self._active or self._records_dirty:
            # paused; or a pass is owed and will read everything — also a pass that
            # FAILED: a repaint is no reason to try a failing pass again
            return
        if self._capture is not None:
            # a read is running: a repaint is no reason to restart it (#452 review
            # round 2 — that restarted it every NET_MAX_WAIT_S on a busy canvas)
            self._net_owed = True
            return
        self._failed_in_pass = False
        self._pass_records(reconciling=True)
        self._follow_ground()

    def _on_date_changed(self, _day: date) -> None:
        """Growth is keyed on the plan date: the dated plants regrow — at most once per
        ``DATE_REGROW_MIN_MS`` while the date keeps changing (DATE PLAYBACK, #531): the
        first change at once, the last one when the interval is over; with
        ``pace_regrowth`` off (a recorded tour, #804) every change at once. The light
        follows every change on its own (``_on_instant_changed``)."""
        now = time.monotonic()
        self._date_moving = (now - self._date_changed_at) * 1000.0 < SEASON_REST_MS
        self._date_changed_at = now
        if not self._active:
            self.mark_dirty()  # paused: the flag is all that happens
            return
        with contextlib.suppress(RuntimeError):  # the #230 teardown guard
            if not self.pace_regrowth:
                self._date_timer.stop()   # this change regrows now: nothing is owed after it
            elif self._date_timer.isActive():
                self.date_deferrals += 1  # the trailing regrowth reads the date then
                return
            waited_ms = (time.monotonic() - self._regrown_at) * 1000.0
            if self.pace_regrowth and waited_ms < DATE_REGROW_MIN_MS:
                self.date_deferrals += 1
                self._date_timer.start(max(1, math.ceil(DATE_REGROW_MIN_MS - waited_ms)))
                return
        self._regrown_at = time.monotonic()
        self.mark_dirty()

    @property
    def season_date(self) -> date | None:
        """The date the lawns' colours show (SEASON PLAYBACK): the plan date the last pass
        read - or an earlier one while the date keeps changing."""
        return self._season_date if self._season_date is not None else self._pass_date

    def _season_date_for(self, day: date) -> date:
        """The date a pass reads the lawns' colours at: ``day`` - or, while the date keeps
        changing, the date the lawns showed (SEASON PLAYBACK: ``SEASON_REST_MS``,
        ``SEASON_MAX_HOLD_MS``). A held answer books the trailing pass that ends the hold."""
        held = self._season_date
        now = time.monotonic()
        quiet_ms = (now - self._date_changed_at) * 1000.0
        waited_ms = (now - self._season_at) * 1000.0
        if (not self.hold_season or held is None or held == day or not self._date_moving
                or quiet_ms >= SEASON_REST_MS or waited_ms >= SEASON_MAX_HOLD_MS):
            self._season_date, self._season_at = day, now
            self._season_held = False
            with contextlib.suppress(RuntimeError):  # the #230 teardown guard
                self._season_timer.stop()
            return day
        self._season_held = True
        return held

    def _settle_season(self, records: Mapping[str, Record]) -> None:
        """After a read that kept an earlier date's lawns: book the pass that ends the hold -
        but only when the plan HAS a lawn. Without one there is nothing to hold: the meadow and
        ``idle`` follow the plan date as before."""
        if not self._season_held:
            return
        if not any(record.kind == "LAWN" for record in records.values()):
            self._season_date, self._season_at = self._pass_date, time.monotonic()
            self._season_held = False
            return
        self.season_deferrals += 1
        now = time.monotonic()
        quiet_ms = (now - self._date_changed_at) * 1000.0
        waited_ms = (now - self._season_at) * 1000.0
        with contextlib.suppress(RuntimeError):
            if not self._season_timer.isActive():
                self._season_timer.start(max(1, math.ceil(min(SEASON_REST_MS - quiet_ms,
                                                              SEASON_MAX_HOLD_MS - waited_ms))))

    def _hold_context(self, records: dict[str, Record]) -> dict[str, Record]:
        """``records`` — or, while their context params change faster than once per
        ``CONTEXT_REBUILD_MIN_MS``, ``records`` with the context params of the records
        the sink holds (CONTEXT PLAYBACK): the first change at once, the rest held back
        until the trailing pass. Only those params are held: the record's own move,
        size or style is never late.

        Only context both the old and new record consume is held. A house retyped to
        a greenhouse drops its door wall immediately; a lawn given a height drops
        blades and cut-outs immediately. Eligible context stays at its old state, an
        absent value included: a lawn's cut-outs come and go as an item crosses its
        box, and that must not end the throttle. A held pass
        keeps the plan's blade budget (``MAX_PLAN_BLADES``): the old blade shares are kept
        while the lawns' total fits it — so a resized lawn leaves the other lawns alone —
        and otherwise no held share is above its new one."""
        applied = self._sync.records
        changed = []
        for item_id, record in records.items():
            before = applied.get(item_id)
            if before is None:
                continue
            old, new = _context_of(before), _context_of(record)
            common = holdable_context(before, record)
            if any(old.get(key) != new.get(key) for key in common):
                changed.append(item_id)
        if not changed:
            return records
        waited_ms = (time.monotonic() - self._context_at) * 1000.0
        if waited_ms >= CONTEXT_REBUILD_MIN_MS:
            self._context_at = time.monotonic()
            return records
        self.context_deferrals += 1
        with contextlib.suppress(RuntimeError):  # the #230 teardown guard
            if not self._context_timer.isActive():
                self._context_timer.start(max(1, math.ceil(CONTEXT_REBUILD_MIN_MS - waited_ms)))
        kept: dict[str, dict[str, ParamValue]] = {}
        for item_id in changed:
            common = holdable_context(applied[item_id], records[item_id])
            params = {key: value for key, value in records[item_id].params.items() if key not in common}
            params.update({key: value for key, value in _context_of(applied[item_id]).items() if key in common})
            kept[item_id] = params
        if not _fits_the_blade_budget(records, kept):
            for item_id, params in kept.items():
                share, held_share = lawn_blade_share(records[item_id].params), lawn_blade_share(params)
                if share is not None and (held_share is None or share < held_share):
                    params[PARAM_LAWN_BLADES] = share
        held = dict(records)
        for item_id, params in kept.items():
            held[item_id] = replace(records[item_id], params=Params(params))
        return held

    def _regrow_if_the_date_moved(self) -> None:
        """The trailing regrowth of a date that kept changing: only if the plan date is
        not the one the last records pass read (an edit's pass may have read it).

        Stamps the regrowth time only when a regrowth is actually owed (#542): a
        no-op trailing check must not defer the next single deliberate date pick.
        """
        if self._clock.plan_date != self._pass_date:
            self._regrown_at = time.monotonic()
            self.mark_dirty()

    def _on_instant_changed(self, _change: SimChange) -> None:
        self._sun_dirty = True  # the light follows every instant
        self._change_came(plan=False)
        self._schedule(self._tick_ms)

    def _tick(self) -> None:
        if not self._active:
            return
        if self._capture is not None:
            # #452: ONE slice of the whole-plan read per turn of the event loop; the
            # slice that ends it applies (``_finish_records``). Nothing else starts
            # while it runs — a change rides with the read after it.
            self._capture_slice()
        if not self._active:
            return  # a slot that ran above hid 3D: the flags are all that happens now
        if self._capture is None:
            if self._records_dirty:
                self._failed_in_pass = False
                self._pass_records()
            elif self._sun_dirty:
                self._failed_in_pass = False
                self._pass_light()
            elif self._ground_owed:
                # a ground pass CONTINUES the pass before it: what failed there still
                # counts, and the outage ends when the work is done (``_end_outage``)
                self._pass_ground()
            if self._selection_dirty and not self._records_dirty:
                # (L1.8) a records pass that went through carried the ring in its own
                # transaction — then this finds nothing left to send; one that gave up
                # left the flag for the next change
                self._pass_selection()
        self._follow_ground()

    def _follow_ground(self) -> None:
        """After a pass: owe a ground pass while tiles are pending — scheduled like any
        pass, so that an edit, the light or a hidden view comes first or stops it."""
        pending = self._sync.ground_pending and not self._sync.poisoned
        self._ground_owed = pending
        if pending and not self._records_dirty:
            # (records still dirty here = the pass was given up: the next CHANGE tries
            # again, never a loop of failing passes — the ground waits with it)
            self._schedule(self._tick_ms)

    def _end_outage(self) -> None:
        """Work that went through with nothing failed on the way — a pass, and the
        ground passes that finish what it left — ends the outage: the next failure is
        said again (``_log_failure``). A records pass whose ground then fails is not
        such work: every edit over a ground that keeps failing would say it again."""
        if not self._failed_in_pass and not self._sync.ground_pending:
            self._failures_logged.clear()

    def _pass_ground(self) -> None:
        """One more slice of pending ground work (module docstring): one bake, no
        snapshot. A failure is contained like the light's — a full pass rebuilds —
        ONCE between two changes of the plan; the next one gives up until the next
        change (``GROUND_RECOVERIES``)."""
        self._ground_owed = False
        started = time.perf_counter()
        try:
            self._sync.continue_ground()
        except Exception as error:  # noqa: BLE001 - a sink that raised: the full pass recovers
            self._ground_recoveries += 1
            if self._ground_recoveries > GROUND_RECOVERIES:
                # it failed again after the rebuild it caused: rebuilding once more would
                # paint the first slice, fail here again, and loop
                self._ground_unfinished = (type(error).__name__, str(error))
                self._give_up(_GROUND_FAILED, error)
                _LOG.debug("3D sync: the 3D ground failed again after its rebuild; it waits "
                           "for the next change")
                self._set_problems(self._skipped, dict(self._failures))
                return
            self._log_failure(_GROUND_FAILED, error)
            self._records_dirty = True
            self._pass_records()
            return
        self.ground_count += 1
        self._end_outage()
        self._set_problems(self._skipped, dict(self._sync.failures))
        # retired 0: tile Models are not counted (module docstring)
        self._done(TickReport(SceneDiff(), False, len(self._sync.records), 0.0,
                              (time.perf_counter() - started) * 1000.0, ground_pass=True))

    def _pass_selection(self) -> None:
        """The selection ring, in a transaction of its own — no snapshot, no builder,
        no model touched. A sink that fails here is recovered by the full pass."""
        self._selection_dirty = False
        started = time.perf_counter()
        try:
            sent = self._sync.send_selection()
        except Exception as error:  # noqa: BLE001 - recover through the full pass
            self._log_failure("sending the selection failed; rebuilding the 3D scene", error)
            self._records_dirty = True
            self._pass_records()
            return
        if sent:
            self.selection_count += 1
            self._done(TickReport(SceneDiff(), False, len(self._sync.records), 0.0,
                                  (time.perf_counter() - started) * 1000.0))

    def _pass_light(self) -> None:
        self._sun_dirty = False
        started = time.perf_counter()
        try:
            self._sync.set_sun(self._sun())
        except Exception as error:  # noqa: BLE001 - recover through the full pass
            self._log_failure("sending the sun failed; rebuilding the 3D scene", error)
            self._records_dirty = True
            self._pass_records()
            return
        self.light_count += 1
        self._done(TickReport(SceneDiff(), False, len(self._sync.records), 0.0,
                              (time.perf_counter() - started) * 1000.0))

    def _pass_records(self, *, reconciling: bool = False) -> None:
        """START a whole-plan read (#452). It runs one item per step in slices of
        ``CAPTURE_SLICE_MS`` between turns of the event loop (``_capture_slice``);
        the records reach the sync in ``_finish_records``, which is the rest of what
        this used to do in one block. A plan whose sum was 4 s to 12.6 s is read the
        same way, but the window answers in between."""
        self._records_dirty = self._sun_dirty = False
        # whatever was repainted before this line is in the snapshot this pass takes:
        # the net has nothing left to look at
        self._net_owed = False
        with contextlib.suppress(RuntimeError):  # the #230 teardown guard
            self._net.stop()
            self._net_settle.stop()
        self._abandon_capture()  # a read still running is superseded by this one
        # THE ONE snapshotting scene of the process. The record layer's outline
        # memories ride a process-wide generation clock: one scene snapshotted
        # tick after tick is answered from memory; several scenes taking turns
        # would recompute everything on every tick. The workspace has one canvas
        # scene and one controller — keep it that way (L1.1's contract).
        self._pass_date = self._clock.plan_date
        self._snapshot_serial += 1
        self._capture_date = self._pass_date
        self._capture_skipped = []
        self._capture_epoch = self._plan_epoch
        self._capture_reconciling = reconciling
        self._capture_started = time.perf_counter()
        try:
            from open_garden_planner.core.phenology import plan_latitude

            self._capture = snapshot_steps(self._scene, self._capture_date,
                                           latitude_deg=plan_latitude(self._location()),
                                           skipped=self._capture_skipped,
                                           season_date=self._season_date_for(self._pass_date))
            try:
                next(self._capture)  # the scene's items are listed HERE, on this turn
            except StopIteration as done:
                # a scene with no items at all: the read is over before one slice
                self._capture = None
                finished: dict[str, Record] = done.value
                self._finish_records(finished)
                return
        except Exception as error:  # noqa: BLE001 - one item never raises; this is the scene itself
            self._capture = None
            self._give_up("the plan could not be read for the 3D view", error)
            return
        self.capturing_changed.emit(True)
        self._capture_slice()

    def _capture_slice(self, *, synchronous: bool = False) -> None:
        """ONE slice of the whole-plan read in progress: up to ``CAPTURE_SLICE_MS`` of
        item reads, then the event loop's turn. The slice that finds the read finished
        applies it (``_finish_records``).

        ``synchronous``: ``flush`` — do not stand in the queue for a turn that is not
        coming; the caller resumes immediately."""
        capture = self._capture
        if capture is None:
            return
        self.capture_slices += 1
        deadline = time.perf_counter() + CAPTURE_SLICE_MS / 1000.0
        try:
            while True:
                next(capture)  # one item — ALWAYS one, whatever the slice's length
                if time.perf_counter() >= deadline:
                    if not synchronous:
                        self._schedule(0)  # the rest of it, next turn
                    return
        except StopIteration as done:
            records = done.value
        except Exception as error:  # noqa: BLE001 - one item never raises; this is the scene itself
            self._capture = None
            self.capturing_changed.emit(False)
            self._give_up("the plan could not be read for the 3D view", error)
            return
        self._capture = None
        self.capturing_changed.emit(False)
        self._finish_records(records, synchronous=synchronous)
        if self._net_owed and not self.dirty:
            self._arm_net()   # the repaint the read deferred: looked at, once quiet

    def _abandon_capture(self) -> None:
        """Drop the whole-plan read in progress, if any: its generation ends with
        ``close()`` (``snapshot_steps``), so what it asked the record layer to
        remember is settled, and the items it held are let go."""
        capture, self._capture = self._capture, None
        if capture is None:
            return
        with contextlib.suppress(Exception):  # a generator that raised is already done
            capture.close()
        self.capturing_changed.emit(False)

    def _drop_flight(self) -> None:
        """Drop a geometry build in progress, and the ticket queued behind it.

        A build is for a DOCUMENT (its records, its ids): a new plan, a reset, hiding 3D
        or shutdown must not apply it to another one ? the next pass reads the plan
        again anyway. A running build cannot be stopped; its answer is discarded."""
        self._flight_pending = None
        flight, self._flight = self._flight, None
        if flight is not None:
            flight[0].cancel()
        with contextlib.suppress(RuntimeError):
            self._prepared_timer.stop()

    def _finish_records(self, records: dict[str, Record], *, synchronous: bool = False) -> None:
        """The records of a finished read are turned into a TICKET (skips, the context
        hold, the sun, the ground stage) and applied ? here, or after the geometry lane
        built their meshes (#452)."""
        skipped = self._capture_skipped
        snapshot_ms = (time.perf_counter() - self._capture_started) * 1000.0
        if not self._lawn_blades:
            records = without_lawn_blades(records)
        self.snapshot_count += 1
        snapshot = records
        records = self._hold_context(snapshot)
        self._settle_season(records)
        width, depth = self._plan_size()
        changes = diff(self._sync.records, records)
        build_ids = tuple(item_id for item_id in (*changes.added, *changes.geometry)
                          if item_id in records)
        ticket = _Ticket(records, snapshot, self._sun(), width, depth, tuple(skipped),
                         snapshot_ms, self._capture_epoch, self._light_epoch,
                         self._capture_reconciling, build_ids, changes, self._pass_date,
                         self._snapshot_serial)
        lane_work = sum(_outline_vertices(ticket.records[i]) for i in build_ids
                        if ticket.records[i].kind not in PLANT_KINDS)
        cutout_work = sum(_cutout_vertices(ticket.records[i]) for i in build_ids
                          if ticket.records[i].kind not in PLANT_KINDS)
        if ((lane_work >= PREPARE_OFF_THREAD_VERTICES
                or cutout_work >= PREPARE_OFF_THREAD_CUTOUT_VERTICES)
                and self._lane is not None and not self._sync.poisoned):
            self._submit(ticket, synchronous=synchronous)
            return
        self._apply_ticket(ticket, synchronous=synchronous)

    def _submit(self, ticket: _Ticket, *, synchronous: bool = False) -> None:
        """Hand the ticket's geometry to the lane. ONE flight at a time: a ticket that
        arrives while one runs waits, and the latest replaces the one waiting ? a busy
        plan is prepared for where it IS, not for every step on the way (#452)."""
        if self._flight is not None:
            self._flight_pending = ticket
            return
        lane = self._lane
        if lane is None:
            self._apply_ticket(ticket, synchronous=synchronous)
            return
        records = {item_id: ticket.records[item_id] for item_id in ticket.build_ids}
        self._flight = (lane.submit(self._sync.prepare, records), ticket)
        self.prepared_count += 1
        if not synchronous:
            self._prepared_timer.start(PREPARE_POLL_MS)

    def _check_prepared(self, *, wait: bool = False) -> None:
        """The lane answered (or ``wait``: block until it does): apply its parts, then
        the ticket that queued behind it."""
        flight, self._flight = self._flight, None
        if flight is None:
            return
        future, ticket = flight
        if not future.done() and not wait:
            self._flight = flight
            self._prepared_timer.start(PREPARE_POLL_MS)
            return
        prepared: dict[str, tuple[MeshPart, ...]] | None
        try:
            prepared = future.result()  # blocks only when ``wait``
        except Exception as error:  # noqa: BLE001 - a lane that raised builds in the pass
            self._log_failure("preparing the 3D geometry failed; it is built in the pass",
                              error)
            prepared = None
        if not self._active:
            self._records_dirty = True  # shown again: the catch-up pass reads the plan
            return
        self._apply_ticket(ticket, prepared=prepared)
        pending, self._flight_pending = self._flight_pending, None
        if pending is not None and self._active:
            self._submit(pending)

    def _apply_ticket(self, ticket: _Ticket, prepared: Mapping[str, tuple[MeshPart, ...]] | None = None,
                      *, synchronous: bool = False) -> None:
        """Apply one pass's records ? the rest of what ``_pass_records`` used to do in
        one block (the apply, its recovery, the report)."""
        if ticket.serial < self._last_applied_serial:
            return  # a newer snapshot already applied; never rewind over it (#1225 r11)
        self._last_applied_serial = ticket.serial
        records, snapshot = ticket.records, ticket.snapshot
        skipped = ticket.skipped
        # the sun the ticket took, unless a LIGHT-ONLY change came while its geometry
        # was built: that change's sun is newer than this pass's records (#452 review)
        sun = self._sun() if ticket.light_epoch != self._light_epoch else ticket.sun
        width, depth = ticket.width, ticket.depth
        snapshot_ms = ticket.snapshot_ms
        stale = ticket.epoch != self._plan_epoch
        if stale:
            # The plan changed while its records were read or its geometry built: this
            # is a coherent snapshot of an earlier moment (that is what a preparation
            # ticket is for). An item DELETED since is not shown again ? it is dropped
            # here; everything else is a moment behind and is corrected by the read
            # this leaves owed.
            current: set[str] = set()
            for item in self._scene.items():
                item_uuid = getattr(item, "item_id", None)
                if item_uuid is not None:
                    current.add(str(item_uuid))
            records = {name: record for name, record in records.items() if name in current}
            snapshot = {name: record for name, record in snapshot.items() if name in current}
            self._records_dirty = True
        started = time.perf_counter()
        changes: SceneDiff | None = None
        if self._sync.poisoned:
            # An engine call failed earlier and the sync refuses every apply until it is
            # reset: go straight there. The failure that left it so was logged when it
            # happened ? by this class, in a pass; if it was not (somebody else's call
            # failed), say once that the scene is being rebuilt, and why. Nothing has
            # failed in THIS pass: if the rebuild goes through, the outage is over.
            if not self._failures_logged:
                self._failures_logged.add(("unknown state", "", ""))
                _LOG.warning("3D sync: the 3D scene was left in an unknown state by a failed "
                             "engine call; rebuilding it")
        else:
            if self._plant_preparer is not None:
                if stale:
                    fresh_diff = diff(self._sync.records, records)
                    plant_build_ids = tuple(
                        item_id
                        for item_id in (*fresh_diff.added, *fresh_diff.geometry)
                        if item_id in records
                    )
                else:
                    plant_build_ids = ticket.build_ids
                forged = self._plant_preparer(records, plant_build_ids)
                if forged:
                    prepared = {**prepared, **forged} if prepared is not None else forged
            try:
                changes = self._sync.apply(
                    records, sun=sun,
                    ground=self._ground(self._sync.records, records, width, depth),
                    prepared=prepared, changes=None if stale else ticket.changes)
            except Exception as error:  # noqa: BLE001 - whatever a sink raised
                self._log_failure(
                    "a pass failed; resetting the 3D scene and applying again", error)
        recovered = changes is None
        if changes is None:
            self.recovery_count += 1
            try:
                self._sync.reset()
                self.scene_reset.emit()
                # a rebuild from scratch applies the plan as it is: nothing held back
                changes = self._sync.apply(
                    snapshot, sun=sun, ground=self._ground({}, snapshot, width, depth))
            except Exception as again:  # noqa: BLE001 - give up for this tick, never crash
                self._give_up("the 3D scene could not be rebuilt", again)
                return
        self.apply_count += 1
        self._last_error = None
        self._given_up = False
        self._end_outage()  # ? if nothing failed, and no ground is left to paint
        if ticket.reconciling:
            self.reconcile_count += 1
            if not changes.is_empty:
                # an edit path changed the plan and told nobody: it is in 3D now (this
                # pass applied it), late by the quiet time ? and it is counted, so that
                # a missing announcement is a number and not a feeling
                self.unannounced_changes += 1
                _LOG.debug("3D sync: the plan changed without an announcement (%s); the "
                           "quiet-time pass found and applied it", _kinds(changes))
        # This pass read the whole plan, so every announcement before it is spent. A
        # repaint of the SAME turn may still be its edit's own (it lands after the
        # pass); one turn later, a repaint is explained only by a NEW announcement.
        # Without the expiry an announcement that repaints nothing (a typed height
        # through its command) left "the revision moved" standing, and the next
        # UNANNOUNCED write's repaint read as explained: the net never armed and the
        # write stayed out of 3D (scoped re-check 2026-10-19, P1-B).
        QTimer.singleShot(0, self._expire_explanation)
        self._set_problems(tuple(skipped), dict(self._sync.failures))
        retired = self._sync.sink.items_retired - self._retired_seen
        self._retired_seen = self._sync.sink.items_retired
        self._done(TickReport(changes, True, len(records), snapshot_ms,
                              (time.perf_counter() - started) * 1000.0, recovered, retired,
                              ticket.reconciling, pass_date=ticket.pass_date,
                              serial=ticket.serial))
        if self._document_pending:
            self._document_pending = False
            self.document_shown.emit()
        if stale and not synchronous:
            self._schedule(0)  # the read this one outlived: one more, with the plan now

    def _done(self, report: TickReport) -> None:
        self.last_tick = report
        if report.snapshot:
            self.last_snapshot_tick = report
        self.applied.emit(report)

    def _log_failure(self, what: str, error: BaseException) -> None:
        """ONE line at ERROR — what failed, the exception's type and its message, the
        message normalised and capped — and the traceback at DEBUG only; the SAME
        failure again, before a pass went through without one, is a DEBUG line.

        An exception here can quote the plan (an item's id, a name, a value), and a
        traceback's last line is that message as it came: a line break in it would
        write a log line of its own into ``app.log``, the file a user sends to
        support (``core/plain_text.py``, §8.11). The log file records INFO and up,
        so the traceback is there for a developer who asks for DEBUG, and nowhere
        else. And a pass that fails the same way on every change would otherwise
        write that file full: one line says it, the next clean pass ends the outage.
        """
        self._failed_in_pass = True
        kind, message = log_text(type(error).__name__), log_text(error)
        signature = (what, kind, message)
        known = self._failures_logged
        if signature in known or len(known) >= _MAX_FAILURES_REMEMBERED:
            _LOG.debug("3D sync: %s (%s: %s) - again", what, kind, message)
            return
        known.add(signature)
        _LOG.error("3D sync: %s (%s: %s)", what, kind, message)
        _LOG.debug("3D sync: %s - traceback", what, exc_info=error)

    def _give_up(self, what: str, error: BaseException) -> None:
        self._log_failure(what, error)
        # nothing was lost: the next CHANGE — of the plan, the date or the light —
        # tries again; a repaint does not (``_reconcile``)
        self._records_dirty = self._sun_dirty = True
        self._given_up = True
        # one normalised, capped line: this text travels (a signal, a property) and an
        # exception's message may quote the plan
        self._last_error = f"{what}: {log_text(error)}"
        self.failed.emit(self._last_error)

    def _set_problems(self, skipped: tuple[SkippedItem, ...],
                      failures: dict[str, BuildFailure]) -> None:
        ground = self._ground_report()
        if (skipped == self._skipped and failures == self._failures
                and ground == self._ground_problems):
            return
        self._skipped, self._failures, self._ground_problems = skipped, failures, ground
        self.problems_changed.emit()

    def _ground_report(self) -> GroundProblems:
        """The baker's and the sync's reports as one plain value."""
        baker = self._baker
        if baker is None:
            return GroundProblems()
        records = self._sync.records
        items = tuple(
            (item_id, records[item_id].kind if item_id in records else "", error_type, message)
            for item_id, (error_type, message) in sorted(baker.failures.items()))
        return GroundProblems(items, len(baker.capped), len(baker.tile_failures),
                              self._sync.ground_failure, self._ground_unfinished)

    def _ground(self, previous: Mapping[str, Record], records: Mapping[str, Record],
                width_cm: float, depth_cm: float) -> GroundSpec | None:
        if width_cm <= 0.0 or depth_cm <= 0.0:
            return None  # a scene without a plan rectangle: no ground to place
        try:
            ground = self._ground_stage(previous, records, width_cm, depth_cm)
        except Exception as error:  # noqa: BLE001 - a broken baker must not blank the garden
            self._log_failure("the ground stage failed; the bare plan rectangle is shown", error)
            ground = GroundSpec(width_cm, depth_cm)
        # A plain QGraphicsScene has no plan properties. A CanvasScene announces
        # changes via its normal plan revision, including through undo/redo.
        surroundings = getattr(self._scene, "surroundings", None)
        return replace(ground, surroundings=surroundings) if isinstance(surroundings, Surroundings) else ground

    def _plan_size(self) -> tuple[float, float]:
        scene = self._scene
        width, depth = getattr(scene, "width_cm", None), getattr(scene, "height_cm", None)
        if isinstance(width, (int, float)) and isinstance(depth, (int, float)):
            return float(width), float(depth)
        rect = scene.sceneRect()
        return float(rect.width()), float(rect.height())

    def _sun(self) -> SunState:
        north = float(self._north())
        location = self._location()
        if not isinstance(location, Mapping) or not location:
            return replace(NO_LOCATION_SUN, north_angle_deg=north)
        place = plan_place(location)
        if place is None:
            _LOG.warning("3D sync: no sun for location %s; using the default light",
                         log_text(repr(location)))
            return replace(NO_LOCATION_SUN, north_angle_deg=north)
        latitude, longitude = place
        try:
            # #806: the moon of the same instant rides along - the night's key light
            return SunState.at_place(latitude, longitude, self._clock.utc, north)
        except (TypeError, ValueError, OverflowError):
            _LOG.warning("3D sync: no sun for location %s; using the default light",
                         log_text(repr(location)))
            return replace(NO_LOCATION_SUN, north_angle_deg=north)
