"""The 3D sync controller against a real canvas and a ``RecordingSink`` (L1.3, ADR-060).

``ui/view3d/sync_controller.Scene3DController`` is the wiring between the plan and
the 3D engine: change signals in, at most one pipeline pass per event-loop turn
out. Everything here runs without a GPU — the sink is the recording double — and
through the REAL signals: the scene's ``plan_changed`` (its plan revision: items,
the undo stack, layers, the canvas size), ``QGraphicsScene.changed`` (a repaint —
which starts no pass, only the net's quiet timer) and the sim clock's two channels.
Gates of the story pinned here: G4 (paused while hidden; one catch-up pass that
equals a from-scratch apply) and G9 (time → light only; date → the dated plants
regrow, nothing else; a destroyed subscriber is never called; a repaint is not a
snapshot). The same in the real main window: ``test_view3d_plan_revision.py``.
"""

from __future__ import annotations

import logging
import math
import time as time_module
from datetime import date, datetime, time, timedelta
from types import SimpleNamespace
from typing import Any

import pytest
from PyQt6 import sip
from PyQt6.QtCore import QElapsedTimer, QPointF, QRectF, QTimer
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import QApplication, QGraphicsRectItem, QGraphicsScene

from open_garden_planner.core.commands import (
    ChangePropertyCommand,
    CreateItemCommand,
    DeleteItemsCommand,
    MoveItemsCommand,
    ResizeItemCommand,
)
from open_garden_planner.core.object_height import METADATA_KEY, explicit_height_cm
from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.core.scene3d import (
    GroundSpec,
    Material,
    Params,
    Record,
    RecordingSink,
    SceneSync,
    SinkProtocolError,
    SunState,
    Transform,
)
from open_garden_planner.core.scene3d import polygon as polygon_module
from open_garden_planner.core.scene3d.builders import plants, production_registry
from open_garden_planner.core.scene3d.camera import Bounds
from open_garden_planner.core.scene3d.context import CONTEXT_PARAMS
from open_garden_planner.core.sim_clock import SimClock
from open_garden_planner.core.solar import solar_position
from open_garden_planner.ui.canvas.canvas_view import CanvasView
from open_garden_planner.ui.canvas.geometry_apply import (
    apply_rect_like_geometry,
    build_rect_resize,
)
from open_garden_planner.ui.canvas.items.circle_item import CircleItem
from open_garden_planner.ui.canvas.items.polygon_item import PolygonItem
from open_garden_planner.ui.canvas.items.rectangle_item import RectangleItem
from open_garden_planner.ui.panels.properties_panel import PropertiesPanel
from open_garden_planner.ui.view3d import snapshot as snapshot_module
from open_garden_planner.ui.view3d import sync_controller
from open_garden_planner.ui.view3d.snapshot import SkipReason, snapshot_records
from open_garden_planner.ui.view3d.sync_controller import (
    NO_LOCATION_SUN,
    Scene3DController,
    TickReport,
    plain_ground,
)
from tests.integration.test_scene3d_plants import drop
from tests.integration.test_scene3d_snapshot import _recolour as recolour_fill

BERLIN = {"latitude": 52.52, "longitude": 13.405}
NOON = datetime(2026, 6, 21, 12, 0)
BEGIN, COMMIT = ("begin", None), ("commit", None)
GROUND, SUN = ("set_ground", None), ("set_sun", None)


class Rig:
    """A canvas, a clock, a recording sink and the controller between them — wired
    the way the workspace wires them."""

    def __init__(self, view: CanvasView, qtbot: Any, *, location: dict[str, float] | None = None,
                 sink: Any = None, registry: Any = None, quiet_ms: int | None = None) -> None:
        self.view, self.qtbot = view, qtbot
        self.scene = view.scene()
        self.commands = view.command_manager
        self.clock = SimClock(NOON)
        self.location = location
        self.sink = sink if sink is not None else RecordingSink()
        # nothing else is wired: the scene announces its own plan (items, the undo
        # stack, layers, the canvas size) and the controller listens to the scene
        self.controller = Scene3DController(
            self.scene, self.clock, lambda: self.location, self.sink, registry,
            **({} if quiet_ms is None else {"quiet_ms": quiet_ms}))
        self.reports: list[TickReport] = []
        self.controller.applied.connect(self.reports.append)
        self.item: Any = None   # the net's tests keep their one bed here
        self.height_panel: Any = None   # ``_set_height``'s Properties panel

    def settle(self) -> list[tuple[str, str | None]]:
        """Let the event loop run until the pipeline is quiet; the sink calls since
        the last ``settle``.

        #1018: a fixed 70 ms is a duration, not a state. On a loaded box the
        geometry lane's answer can arrive after it, so a pass that asked the lane
        was counted before its apply. When the controller is active, wait for its
        own "nothing owed" condition (the project's condition wait — a real hang
        still fails), then drain the turn it settled in. (``idle`` also waits for a
        net pass, which needs a pane this bare rig never gives it; ``dirty`` is the
        pipeline's own work and is what the old wait really meant.)
        """
        if self.controller.active:
            # ``_given_up`` is the controller's own "this pass will not be retried
            # until something changes" — the same escape the old fixed wait gave a
            # failing sink. A Qt elapsed timer, not ``time.monotonic``: a bounded
            # condition wait, not a wall-clock assertion (the perf-marker guard's
            # distinction), and it never nests the event loop the way waitUntil can.
            clock = QElapsedTimer()
            clock.start()
            while (
                self.controller.active
                and not getattr(self.controller, "_given_up", False)
                and (self.controller.dirty or self.controller.ground_owed)
                and not clock.hasExpired(15_000)
            ):
                self.qtbot.wait(10)
            assert not (
                self.controller.active
                and not getattr(self.controller, "_given_up", False)
                and (self.controller.dirty or self.controller.ground_owed)
            ), "Rig.settle timed out waiting for the pipeline"
        self.qtbot.wait(70)
        calls = self.recorder.ops()
        self.recorder.clear_calls()
        return calls

    @property
    def recorder(self) -> RecordingSink:
        return self.sink if isinstance(self.sink, RecordingSink) else self.sink.inner

    def bed(self, x: float = 400.0, y: float = 300.0) -> RectangleItem:
        item = RectangleItem(x, y, 300.0, 200.0, object_type=ObjectType.RAISED_BED,
                             layer_id=self.scene.active_layer.id)
        self.commands.execute(CreateItemCommand(self.scene, item, "bed"))
        return item

    def assert_equals_a_from_scratch_apply(self) -> None:
        """Incremental == full rebuild, for what the controller sent."""
        sync = self.controller.sync
        fresh_sink = RecordingSink()
        fresh = SceneSync(fresh_sink, sync.registry)
        fresh.apply(snapshot_records(self.scene, self.clock.plan_date),
                    sun=sync.sun, ground=sync.ground)
        assert self.recorder.state() == fresh_sink.state() == sync.expected_state()


@pytest.fixture()
def rig(canvas: CanvasView, qtbot) -> Rig:
    return Rig(canvas, qtbot)


def test_surroundings_switches_receivers_without_moving_the_plan_or_framing(rig: Rig) -> None:
    from open_garden_planner.core.surroundings import Surroundings

    rig.bed()
    rig.controller.set_active(True)
    rig.settle()
    before = rig.controller.plan_bounds()
    for outside in (Surroundings("paved", 900), Surroundings("gravel", 900), Surroundings()):
        rig.scene.set_surroundings(outside)
        assert rig.controller.dirty
        assert rig.settle() == [("begin", None), GROUND, ("commit", None)]
        assert rig.sink.ground.surroundings == outside
        assert rig.controller.plan_bounds() == before
        rig.assert_equals_a_from_scratch_apply()



# ── #452: a whole-plan read in slices, between turns of the event loop ───────


def _fan(rig: Rig, count: int = 6, vertices: int = 40) -> list[PolygonItem]:
    """``count`` separate polygons ? one item per step of a cooperative read."""
    made: list[PolygonItem] = []
    for index in range(count):
        cx = 300.0 + index * 260.0
        ring = [QPointF(cx + 60.0 * math.cos(i * 2.0 * math.pi / vertices),
                        cx + 60.0 * math.sin(i * 2.0 * math.pi / vertices))
                for i in range(vertices)]
        item = PolygonItem(ring, object_type=ObjectType.GENERIC_POLYGON,
                           layer_id=rig.scene.active_layer.id)
        rig.commands.execute(CreateItemCommand(rig.scene, item, "fan"))
        made.append(item)
    return made


def _one_item_per_slice(monkeypatch: pytest.MonkeyPatch) -> None:
    """A slice short enough that exactly one item is read per turn: the read is then
    observable step by step, instead of finishing inside its first 4 ms."""
    monkeypatch.setattr(sync_controller, "CAPTURE_SLICE_MS", 0.0)


def test_a_whole_plan_read_runs_in_slices_and_lands_whole(
        rig: Rig, qtbot, monkeypatch: pytest.MonkeyPatch) -> None:
    """#452: the read is sliced, nothing is applied by half of it, and what lands is
    the whole plan ? identical to a synchronous snapshot (no budget across items)."""
    _one_item_per_slice(monkeypatch)
    items = _fan(rig, 6)
    started: list[int] = []
    ticks: list[int] = []
    rig.controller.capturing_changed.connect(lambda reading: started.append(reading))
    timer = QTimer()
    timer.setInterval(0)
    timer.timeout.connect(lambda: ticks.append(rig.controller.capture_slices))
    timer.start()
    rig.controller.set_active(True)
    rig.settle()
    timer.stop()
    assert started == [True, False], "the read announced its start and its end"
    assert rig.controller.capture_slices > 1, "one item per slice: the read was sliced"
    assert rig.controller.apply_count == 1
    assert set(rig.controller.sync.records) == {str(item.item_id) for item in items}
    rig.assert_equals_a_from_scratch_apply()
    assert any(0 < tick < rig.controller.capture_slices for tick in ticks), (
        "the event loop got its turn while the read was still running")


def test_a_change_during_the_read_is_read_again_and_converges(
        rig: Rig, qtbot, monkeypatch: pytest.MonkeyPatch) -> None:
    """A snapshot of an earlier moment is applied ? a coherent one, not a mixture ?
    and the read it leaves owed applies the change: a coherent-later, converging."""
    _one_item_per_slice(monkeypatch)
    items = _fan(rig, 6)
    moved: list[bool] = []

    def move_now(reading: bool) -> None:
        if reading and not moved:
            moved.append(True)
            rig.commands.execute(MoveItemsCommand([items[0]], QPointF(35.5, -12.25)))

    rig.controller.capturing_changed.connect(move_now)
    rig.controller.set_active(True)
    rig.settle()
    assert moved == [True]
    assert rig.controller.apply_count == 2, "the read, then the read the change owed"
    rig.assert_equals_a_from_scratch_apply()
    truth = snapshot_records(rig.scene, rig.clock.plan_date)
    assert rig.controller.sync.records[str(items[0].item_id)].transform == truth[
        str(items[0].item_id)].transform


def test_an_item_deleted_during_the_read_is_not_shown_again(
        rig: Rig, qtbot, monkeypatch: pytest.MonkeyPatch) -> None:
    """The item was read before it was deleted: the apply drops it (it is in the
    scene no more), and it is not reported as a problem either."""
    _one_item_per_slice(monkeypatch)
    items = _fan(rig, 6)
    doomed = items[0]   # the read's first item (bottom of the paint order)
    deleted: list[bool] = []

    def delete_now(reading: bool) -> None:
        if reading and not deleted:
            deleted.append(True)
            rig.commands.execute(DeleteItemsCommand(rig.scene, [doomed]))

    rig.controller.capturing_changed.connect(delete_now)
    rig.controller.set_active(True)
    rig.settle()
    assert deleted == [True]
    ids = set(rig.controller.sync.records)
    assert str(doomed.item_id) not in ids, "deleted: never shown again"
    assert ids == {str(item.item_id) for item in items[1:]}
    assert rig.controller.skipped == (), "a deletion is not a problem"


def test_a_document_change_drops_the_read_in_progress(
        rig: Rig, qtbot, monkeypatch: pytest.MonkeyPatch) -> None:
    """A new plan's read must never be assembled from the old plan's items."""
    _one_item_per_slice(monkeypatch)
    _fan(rig, 6)
    replaced: list[bool] = []

    def replace_now(reading: bool) -> None:
        if reading and not replaced:
            replaced.append(True)
            rig.controller.document_changed()

    rig.controller.capturing_changed.connect(replace_now)
    rig.controller.set_active(True)
    rig.settle()
    assert replaced == [True]
    assert rig.controller.capturing is False, "the old plan's read was closed"
    assert rig.controller.apply_count == 1, "only the new plan's read applied"
    assert rig.controller.snapshot_count == 1
    rig.assert_equals_a_from_scratch_apply()


def test_hiding_drops_the_read_and_the_return_reads_the_plan_again(
        rig: Rig, qtbot, monkeypatch: pytest.MonkeyPatch) -> None:
    _one_item_per_slice(monkeypatch)
    items = _fan(rig, 6)
    hidden: list[bool] = []

    def hide_now(reading: bool) -> None:
        if reading and not hidden:
            hidden.append(True)
            rig.controller.set_active(False)

    rig.controller.capturing_changed.connect(hide_now)
    rig.controller.set_active(True)
    rig.settle()
    assert hidden == [True]
    assert rig.controller.capturing is False and rig.controller.apply_count == 0
    assert rig.controller.dirty, "the plan was never sent: the catch-up pass owes it"
    rig.controller.set_active(True)
    rig.settle()
    assert rig.controller.apply_count == 1
    assert set(rig.controller.sync.records) == {str(item.item_id) for item in items}


def test_flush_finishes_a_read_in_one_call(
        rig: Rig, qtbot, monkeypatch: pytest.MonkeyPatch) -> None:
    """A caller that needs the scene current is not made to wait for the event loop."""
    _one_item_per_slice(monkeypatch)
    items = _fan(rig, 6)
    rig.controller.set_active(True)
    rig.controller.flush()
    assert rig.controller.capturing is False and rig.controller.capture_slices > 1
    assert rig.controller.apply_count == 1
    assert set(rig.controller.sync.records) == {str(item.item_id) for item in items}
    rig.assert_equals_a_from_scratch_apply()


def test_a_heavy_build_is_prepared_on_the_geometry_lane(
        rig: Rig, qtbot, monkeypatch: pytest.MonkeyPatch) -> None:
    """#452: a pass whose builders would hold the GUI thread hands them to the worker
    and applies what comes back. The records, the sink calls and the state are the
    same as the synchronous path's."""
    monkeypatch.setattr(sync_controller, "PREPARE_OFF_THREAD_VERTICES", 0)
    items = _fan(rig, 6)
    rig.controller.set_active(True)
    rig.settle()
    assert rig.controller.prepared_count == 1, "the pass asked the lane"
    assert rig.controller.apply_count == 1, "and its answer was one apply"
    assert set(rig.controller.sync.records) == {str(item.item_id) for item in items}
    rig.assert_equals_a_from_scratch_apply()


def test_a_contextual_cutout_work_is_prepared_on_the_geometry_lane(
        rig: Rig, qtbot, monkeypatch: pytest.MonkeyPatch) -> None:
    """3D-003 round 3: contextual relief cut-out work routes the pass to the lane
    even when the outline vertices alone stay below the synchronous budget (a
    SAND court's four outline vertices hide its cut-out masks)."""
    monkeypatch.setattr(sync_controller, "PREPARE_OFF_THREAD_VERTICES", 10**9)
    monkeypatch.setattr(sync_controller, "PREPARE_OFF_THREAD_CUTOUT_VERTICES", 1)
    monkeypatch.setattr(sync_controller, "_cutout_vertices", lambda _record: 5952)
    items = _fan(rig, 6)
    rig.controller.set_active(True)
    rig.settle()
    assert rig.controller.prepared_count == 1, "the cut-out work asked the lane"
    assert rig.controller.apply_count == 1, "and its answer was one apply"
    assert set(rig.controller.sync.records) == {str(item.item_id) for item in items}
    rig.assert_equals_a_from_scratch_apply()


def test_cutout_vertices_read_the_lawn_cutouts_param() -> None:
    """The lane estimate counts the contextual masks the outline count misses."""
    rings = (((0.0, 0.0), (1.0, 0.0), (0.0, 1.0)),) * 3
    record = SimpleNamespace(params={"lawn_cutouts": rings})
    assert sync_controller._cutout_vertices(record) == 9  # type: ignore[arg-type]
    empty = SimpleNamespace(params={})
    assert sync_controller._cutout_vertices(empty) == 0  # type: ignore[arg-type]


def test_a_small_change_is_built_in_the_pass_itself(rig: Rig, qtbot) -> None:
    """A millisecond build does not wait for a worker: the edit lands in its own pass."""
    rig.bed()
    rig.controller.set_active(True)
    rig.settle()
    assert rig.controller.prepared_count == 0
    assert rig.controller.apply_count == 1 and len(rig.controller.sync.records) == 1
    rig.assert_equals_a_from_scratch_apply()


def test_flush_waits_for_the_geometry_lane(rig: Rig, qtbot, monkeypatch: pytest.MonkeyPatch) -> None:
    """A caller that needs the scene current blocks on the lane instead of polling."""
    monkeypatch.setattr(sync_controller, "PREPARE_OFF_THREAD_VERTICES", 0)
    items = _fan(rig, 6)
    rig.controller.set_active(True)
    rig.controller.flush()
    assert rig.controller.prepared_count == 1 and rig.controller.apply_count == 1
    assert rig.controller.dirty is False
    assert set(rig.controller.sync.records) == {str(item.item_id) for item in items}
    rig.assert_equals_a_from_scratch_apply()



def test_an_item_deleted_after_it_was_read_is_dropped_by_the_same_pass(
        rig: Rig, qtbot, monkeypatch: pytest.MonkeyPatch) -> None:
    """The epoch is the READ's: an item read before the deletion is in the read's
    records, and the apply must still not show it (review P1).

    The deletion is hooked between two SLICES of the real read ? after the item was
    read (it is first in the paint order) and before the read ends."""
    _one_item_per_slice(monkeypatch)
    items = _fan(rig, 6)
    doomed = items[0]
    deleted: list[bool] = []
    first_apply: list[tuple[str, ...]] = []
    controller_class = type(rig.controller)
    real_slice = controller_class._capture_slice  # noqa: SLF001

    def slice_then_delete(self: Any, *, synchronous: bool = False) -> None:
        real_slice(self, synchronous=synchronous)
        if self._capture is not None and not deleted:  # noqa: SLF001
            deleted.append(True)
            rig.commands.execute(DeleteItemsCommand(rig.scene, [doomed]))

    monkeypatch.setattr(controller_class, "_capture_slice", slice_then_delete)
    rig.controller.applied.connect(lambda report: first_apply.append(report.changes.added)
                                   if report.snapshot else None)
    rig.controller.set_active(True)
    qtbot.waitUntil(lambda: rig.controller.idle, timeout=5000)
    assert deleted == [True] and first_apply
    assert str(doomed.item_id) not in first_apply[0], "dropped by the pass that read it"
    assert str(doomed.item_id) not in rig.controller.sync.records


def _slow_prepare(monkeypatch: pytest.MonkeyPatch, rig: Rig, seconds: float = 0.15) -> None:
    """Make the lane's build take long enough to change the plan while it runs."""
    real = type(rig.controller.sync).prepare

    def prepare(self: Any, records: Any) -> Any:
        time_module.sleep(seconds)
        return real(self, records)

    monkeypatch.setattr(type(rig.controller.sync), "prepare", prepare)
    monkeypatch.setattr(sync_controller, "PREPARE_OFF_THREAD_VERTICES", 0)


def test_a_light_change_during_the_build_is_not_overwritten(
        rig: Rig, qtbot, monkeypatch: pytest.MonkeyPatch) -> None:
    """A ticket carries the sun of its read; a LIGHT-ONLY change during the build must
    win, not be replaced by the older sun (review P1)."""
    _slow_prepare(monkeypatch, rig)
    # A place, so the clock change IS a light change: without one the sun is the
    # no-location constant, and this test could only have passed while the first
    # pass had not applied yet (#1018 hardened `Rig.settle` and exposed that).
    rig.location = BERLIN
    _fan(rig, 3)
    rig.controller.set_active(True)
    rig.settle()                      # the first build, with the noon sun
    before = rig.controller.sync.sun
    started: list[bool] = []

    rig.bed(400.0, 400.0)   # a new item: a heavy pass, built on the lane
    qtbot.waitUntil(lambda: rig.controller._flight is not None, timeout=5000)  # noqa: SLF001
    started.append(True)
    rig.clock.set_time_of_day(time(9, 0))   # ? while its geometry is being built
    qtbot.waitUntil(lambda: rig.controller.idle, timeout=5000)
    assert started and rig.controller.sync.sun != before, "the new light was sent"
    assert rig.controller.sync.sun == rig.controller._sun(), (  # noqa: SLF001
        "a light change during the build is the one that lands")


def test_hiding_drops_a_build_in_progress(
        rig: Rig, qtbot, monkeypatch: pytest.MonkeyPatch) -> None:
    _slow_prepare(monkeypatch, rig)
    _fan(rig, 3)
    hidden: list[bool] = []

    rig.controller.set_active(True)
    qtbot.waitUntil(lambda: rig.controller._flight is not None, timeout=5000)  # noqa: SLF001
    hidden.append(True)
    rig.controller.set_active(False)   # the build is in flight: drop it
    assert rig.controller._flight is None and rig.controller._flight_pending is None
    assert rig.controller.apply_count == 0 and rig.controller.dirty
    rig.controller.set_active(True)
    qtbot.waitUntil(lambda: rig.controller.idle, timeout=5000)
    assert rig.controller.apply_count == 1, "one pass of the plan, no stale one"


def test_a_document_change_drops_a_build_in_progress(
        rig: Rig, qtbot, monkeypatch: pytest.MonkeyPatch) -> None:
    """The build is for a DOCUMENT: a new plan must not receive its records."""
    _slow_prepare(monkeypatch, rig)
    _fan(rig, 3)
    replaced: list[bool] = []
    controller_class = type(rig.controller)
    real_submit = controller_class._submit  # noqa: SLF001

    def submit_then_replace(self: Any, ticket: Any, *, synchronous: bool = False) -> None:
        real_submit(self, ticket, synchronous=synchronous)
        if not replaced:
            replaced.append(True)
            self.document_changed()   # ? while the build runs

    monkeypatch.setattr(controller_class, "_submit", submit_then_replace)
    rig.controller.set_active(True)
    qtbot.waitUntil(lambda: rig.controller.idle, timeout=5000)
    assert replaced == [True]
    assert rig.controller._flight is None and rig.controller._flight_pending is None
    assert rig.controller.apply_count >= 1
    assert len(rig.controller.sync.records) == 3
    rig.assert_equals_a_from_scratch_apply()


# ── G4: paused while hidden, one catch-up pass ───────────────────────────────


def test_nothing_happens_before_3d_is_ever_shown(rig: Rig) -> None:
    rig.bed()
    assert rig.settle() == []
    assert rig.controller.snapshot_count == 0 and rig.controller.apply_count == 0
    assert rig.controller.dirty is True


def test_the_first_show_is_one_pass_with_sun_and_ground_in_the_same_transaction(rig: Rig) -> None:
    bed = rig.bed()
    rig.controller.set_active(True)
    assert rig.controller.snapshot_count == 0, "the pass waits for the event loop: the pane paints first"
    assert rig.settle() == [BEGIN, ("add", str(bed.item_id)), GROUND, SUN, COMMIT]
    assert (rig.controller.snapshot_count, rig.controller.apply_count) == (1, 1)
    assert rig.recorder.ground == GroundSpec(5000.0, 3000.0)
    assert rig.recorder.sun == NO_LOCATION_SUN
    rig.assert_equals_a_from_scratch_apply()
    report = rig.reports[-1]
    assert report.snapshot and report.records == 1 and report.changes.added == (str(bed.item_id),)


def test_hidden_edits_cause_no_snapshot_and_no_sink_call_and_one_catch_up_pass(rig: Rig) -> None:
    """Gate G4. Every kind of change while 3D is hidden leaves a flag and nothing else."""
    bed = rig.bed()
    rig.controller.set_active(True)
    rig.settle()
    rig.controller.set_active(False)
    before = (rig.controller.snapshot_count, rig.controller.apply_count, rig.controller.light_count)

    tree = CircleItem(1500.0, 900.0, 120.0, object_type=ObjectType.TREE,
                      layer_id=rig.scene.active_layer.id)
    edits = 0
    rig.commands.execute(CreateItemCommand(rig.scene, tree, "tree"))
    rig.commands.execute(MoveItemsCommand([bed], QPointF(137.25, -42.5)))
    rig.commands.execute(recolour_fill(bed, QColor(200, 30, 30)))
    old, new = build_rect_resize(bed, 500.0, 120.0, keep_center=True)
    rig.commands.execute(ResizeItemCommand(bed, old, new, apply_rect_like_geometry))
    rig.commands.undo()
    rig.commands.redo()
    rig.commands.execute(DeleteItemsCommand(rig.scene, [tree]))
    rig.commands.undo()
    edits += 8
    for index in range(20):
        rig.commands.execute(MoveItemsCommand([bed], QPointF(1.0 + index, 0.5)))
        edits += 1
    rig.clock.set_date(date(2026, 8, 1))
    rig.clock.set_time_of_day(time(17, 30))
    bed.metadata[METADATA_KEY] = 75.0
    rig.controller.mark_dirty()
    rig.controller.refresh_sun()
    rig.controller.document_changed()
    assert edits == 28

    assert rig.settle() == []
    assert (rig.controller.snapshot_count, rig.controller.apply_count,
            rig.controller.light_count) == before
    assert rig.controller.dirty is True

    rig.controller.set_active(True)
    calls = rig.settle()
    assert calls[0] == BEGIN and calls[-1] == COMMIT and calls.count(BEGIN) == 1
    assert (rig.controller.snapshot_count, rig.controller.apply_count) == (before[0] + 1, before[1] + 1)
    assert rig.controller.dirty is False
    rig.assert_equals_a_from_scratch_apply()


def test_coming_back_with_nothing_changed_costs_nothing(rig: Rig) -> None:
    rig.bed()
    rig.controller.set_active(True)
    rig.settle()
    counts = (rig.controller.snapshot_count, rig.controller.apply_count)
    for _ in range(5):
        rig.controller.set_active(False)
        rig.controller.set_active(True)
    assert rig.settle() == []
    assert (rig.controller.snapshot_count, rig.controller.apply_count) == counts


def test_hiding_cancels_a_pass_that_was_only_scheduled(rig: Rig) -> None:
    bed = rig.bed()
    rig.controller.set_active(True)
    rig.settle()
    counts = rig.controller.snapshot_count
    rig.commands.execute(MoveItemsCommand([bed], QPointF(10.0, 0.0)))
    rig.controller.set_active(False)   # before the event loop ran
    assert rig.settle() == []
    assert rig.controller.snapshot_count == counts and rig.controller.dirty is True
    rig.controller.flush()             # "run what is pending" is not a way round the pause
    assert rig.recorder.ops() == [] and rig.controller.snapshot_count == counts


# ── the edit session ─────────────────────────────────────────────────────────


def test_an_edit_session_sends_the_minimal_calls_one_pass_per_turn(rig: Rig) -> None:
    rig.controller.set_active(True)
    assert rig.settle() == [BEGIN, GROUND, SUN, COMMIT]  # an empty plan: its ground and light

    bed = rig.bed()
    bed_id = str(bed.item_id)
    assert rig.settle() == [BEGIN, ("add", bed_id), COMMIT]

    rig.commands.execute(MoveItemsCommand([bed], QPointF(137.25, -42.5)))
    assert rig.settle() == [BEGIN, ("update_transform", bed_id), COMMIT]

    rig.commands.execute(recolour_fill(bed, QColor(200, 30, 30)))
    assert rig.settle() == [BEGIN, ("update_material", bed_id), COMMIT]

    old, new = build_rect_resize(bed, 500.0, 120.0, keep_center=True)
    rig.commands.execute(ResizeItemCommand(bed, old, new, apply_rect_like_geometry))
    assert rig.settle() == [BEGIN, ("replace_geometry", bed_id), COMMIT]

    rig.commands.execute(DeleteItemsCommand(rig.scene, [bed]))
    assert rig.settle() == [BEGIN, ("remove", bed_id), COMMIT]
    rig.commands.undo()
    assert rig.settle() == [BEGIN, ("add", bed_id), COMMIT]

    snapshots = rig.controller.snapshot_count
    bed.setSelected(True)     # a selection repaints the scene: no pass, and nothing to send
    bed.setSelected(False)
    assert rig.settle() == [] and rig.controller.snapshot_count == snapshots
    rig.assert_equals_a_from_scratch_apply()
    assert rig.controller.recovery_count == 0 and rig.controller.last_error is None
    assert rig.controller.unannounced_changes == 0, "every edit above announced itself"


def test_many_edits_in_one_turn_of_the_event_loop_are_one_snapshot(rig: Rig) -> None:
    bed = rig.bed()
    rig.controller.set_active(True)
    rig.settle()
    snapshots = rig.controller.snapshot_count
    for index in range(40):
        rig.commands.execute(MoveItemsCommand([bed], QPointF(1.0 + index, 0.0)))
    rig.controller.flush()
    assert rig.controller.snapshot_count == snapshots + 1
    assert rig.recorder.ops() == [BEGIN, ("update_transform", str(bed.item_id)), COMMIT]


def test_one_command_is_one_snapshot_although_several_signals_announce_it(rig: Rig) -> None:
    """A move by command announces itself more than once — the item's own notice, the
    undo stack's ``stack_changed`` — and the scene's ``changed`` follows a moment later
    (it is queued). The announcements share one pass (a posted event, one per turn),
    and the repaint is explained by them: it starts nothing."""
    bed = rig.bed()
    rig.controller.set_active(True)
    rig.settle()
    for index in range(10):
        snapshots = rig.controller.snapshot_count
        rig.commands.execute(MoveItemsCommand([bed], QPointF(3.0 + index, 1.0)))
        assert rig.controller.snapshot_count == snapshots, "not inside the command"
        calls = rig.settle()
        assert calls == [BEGIN, ("update_transform", str(bed.item_id)), COMMIT]
        assert rig.controller.snapshot_count == snapshots + 1


def test_a_height_typed_into_the_metadata_reaches_3d_through_the_undo_stack_signal(rig: Rig) -> None:
    """A metadata-only edit repaints nothing and moves no item: the undo stack's
    ``stack_changed`` is its announcement (the scene's plan revision follows it)."""
    bed = rig.bed()
    rig.controller.set_active(True)
    rig.settle()
    bed.metadata[METADATA_KEY] = 75.0
    rig.commands.stack_changed.emit()
    assert rig.settle() == [BEGIN, ("replace_geometry", str(bed.item_id)), COMMIT]


def test_a_metadata_write_round_the_undo_stack_reaches_3d_through_the_nudge(rig: Rig) -> None:
    """… and a writer that goes round the stack too says so itself:
    ``CanvasScene.note_plan_changed()`` — at once, not after the quiet time."""
    bed = rig.bed()
    rig.controller.set_active(True)
    rig.settle()
    bed.metadata[METADATA_KEY] = 75.0
    rig.scene.note_plan_changed()
    assert rig.settle() == [BEGIN, ("replace_geometry", str(bed.item_id)), COMMIT]
    assert rig.reports[-1].reconciled is False and rig.controller.unannounced_changes == 0


def test_an_edit_reaches_3d_while_the_canvas_itself_is_hidden(rig: Rig) -> None:
    """3D mode hides the canvas view. An item's own notice does not need a view."""
    bed = rig.bed()
    rig.view.hide()
    rig.controller.set_active(True)
    rig.settle()
    bed.setPos(bed.pos() + QPointF(50.0, 0.0))   # no command, no stack signal: the item alone
    assert rig.settle() == [BEGIN, ("update_transform", str(bed.item_id)), COMMIT]


def test_a_resized_canvas_moves_the_ground(rig: Rig) -> None:
    rig.controller.set_active(True)
    rig.settle()
    rig.scene.resize_canvas(8000.0, 6000.0)
    assert rig.settle() == [BEGIN, GROUND, COMMIT]
    assert rig.recorder.ground == GroundSpec(8000.0, 6000.0)
    assert rig.controller.plan_bounds() == Bounds.of_plan(8000.0, 6000.0, 0.0)


# ── the net: a repaint is not an edit; an edit nobody announced still arrives ──
#
# ``QGraphicsScene.changed`` fires for every repaint. It starts no pass (the reviewer
# counted, in the real window: 10 time changes with the sun simulation on = 10 whole-
# plan snapshots, 20 preview mouse moves = 20). It (re)starts one quiet timer, and
# after the quiet time one reconciliation pass runs — which finds nothing unless an
# edit path forgot to announce itself.

QUIET = 150   # ms — the net's quiet time in these tests (the app's: NET_QUIET_MS)


def _net_rig(canvas: CanvasView, qtbot: Any, **options: Any) -> Rig:
    rig = Rig(canvas, qtbot, quiet_ms=QUIET, **options)
    rig.item = rig.bed()
    rig.controller.set_active(True)
    rig.qtbot.wait(QUIET * 3)   # the first pass — and whatever its own repaint asked for
    rig.recorder.clear_calls()
    return rig


def _turns(count: int = 3) -> None:
    """Let queued signals and posted events be delivered — without letting time pass."""
    for _ in range(count):
        QApplication.processEvents()


def _select(rig: Rig) -> None:
    rig.item.setSelected(not rig.item.isSelected())


def _preview(rig: Rig) -> None:
    rubber = QGraphicsRectItem(QRectF(100.0, 100.0, 40.0, 30.0))
    rig.scene.addItem(rubber)
    _turns(1)
    rubber.setRect(QRectF(100.0, 100.0, 80.0, 60.0))
    _turns(1)
    rig.scene.removeItem(rubber)


@pytest.mark.parametrize("repaint", [
    _select, _preview, lambda rig: rig.item.update(), lambda rig: rig.scene.update(),
    lambda rig: rig.item.setOpacity(0.5 if rig.item.opacity() == 1.0 else 1.0),
], ids=["selection", "tool_preview", "item_update", "scene_update", "opacity"])
def test_a_repaint_takes_no_snapshot_and_one_reconciliation_once_the_scene_is_quiet(
        canvas: CanvasView, qtbot, repaint: Any) -> None:
    rig = _net_rig(canvas, qtbot)
    controller = rig.controller
    snapshots, reconciled = controller.snapshot_count, controller.reconcile_count
    changed: list[int] = []
    rig.scene.changed.connect(lambda *_regions: changed.append(1))
    for _ in range(20):
        repaint(rig)
        _turns()
    assert len(changed) >= 10, "the scene did repaint, again and again"
    assert controller.snapshot_count == snapshots, "… and not one snapshot was taken for it"
    assert rig.recorder.ops() == []
    qtbot.wait(QUIET * 3)
    assert controller.snapshot_count == snapshots + 1, "ONE pass, once the scene was quiet"
    assert controller.reconcile_count == reconciled + 1
    report = rig.reports[-1]
    assert report.reconciled is True and report.snapshot is True and report.changes.is_empty
    assert rig.recorder.ops() == [], "it found nothing: no engine call"
    assert controller.unannounced_changes == 0
    qtbot.wait(QUIET * 3)
    assert controller.snapshot_count == snapshots + 1, "and then nothing: no timer spins"


def test_a_quiet_timer_that_fired_after_a_blocked_loop_waits_for_a_settle(
        canvas: CanvasView, qtbot) -> None:
    """#452, the CI finding: a quiet timer can fire LATE — the 2D side held the GUI
    thread for longer than ``NET_QUIET_MS`` — and the repaint from before that block is
    the next thing the loop delivers. Reconciling on the late fire read the whole plan
    for a preview that changed nothing, and slicing that read put it into the turns
    that followed (the preview-move gate measured 4.6x Plan on the runner).

    The fire therefore starts a settle (``NET_SETTLE_MS``); the queued repaint restarts
    the quiet time, and only a scene that stays still settles into the pass."""
    rig = _net_rig(canvas, qtbot)
    controller, bed = rig.controller, rig.item
    snapshots = controller.snapshot_count
    bed.metadata[METADATA_KEY] = 75.0        # no announcement, no command
    bed.update()
    _turns()                                 # the repaint arms the net's quiet timer
    time_module.sleep(QUIET / 1000.0 * 2.5)  # the GUI thread blocked: the timer is late
    QApplication.processEvents()             # ... and fires now, with nothing to paint
    assert controller.snapshot_count == snapshots, "the late fire settled, it did not read"
    bed.setSelected(True)                    # the repaint the block kept from the loop
    _turns()
    assert controller.snapshot_count == snapshots, "the repaint restarted the quiet time"
    qtbot.wait(QUIET * 3)
    assert controller.snapshot_count == snapshots + 1, "a scene that really settled reads ONCE"
    assert controller.unannounced_changes == 1, "and the write nobody announced was found"


def test_the_apps_quiet_time_is_twice_the_sun_animations_tick() -> None:
    """While "Animate" runs, the shadows repaint every tick. A quiet time below the tick
    would reconcile BETWEEN two ticks — a snapshot per tick again."""
    from open_garden_planner.ui.widgets import sun_sim_toolbar

    assert sync_controller.NET_QUIET_MS == 400
    assert sync_controller.NET_QUIET_MS >= 2 * sun_sim_toolbar._ANIMATE_INTERVAL_MS
    assert sync_controller.NET_MAX_WAIT_S * 1000.0 > 10 * sync_controller.NET_QUIET_MS


def test_an_edit_nobody_announced_is_in_3d_after_the_quiet_time_and_is_counted(
        canvas: CanvasView, qtbot, caplog: pytest.LogCaptureFixture) -> None:
    """A writer that changes what an item IS — here its height, in ``metadata`` —
    without a command, without moving it and without the nudge, but with a repaint
    (the shipped ad-hoc "nudge" was ``item.update()``). Nothing announces it; the net
    finds it: applied after the quiet time, counted, one DEBUG line that says what
    KIND of difference it was and names no item."""
    rig = _net_rig(canvas, qtbot)
    controller, bed = rig.controller, rig.item
    with caplog.at_level(logging.DEBUG, logger=LOGGER):
        bed.metadata[METADATA_KEY] = 75.0
        bed.update()
        _turns()
        assert rig.recorder.ops() == [] and controller.unannounced_changes == 0, "not at once"
        qtbot.wait(QUIET * 3)
    assert rig.recorder.ops() == [BEGIN, ("replace_geometry", str(bed.item_id)), COMMIT]
    assert controller.unannounced_changes == 1 and rig.reports[-1].reconciled is True
    said = [record for record in caplog.records
            if record.name == LOGGER and "without an announcement" in record.getMessage()]
    assert [(record.levelno, record.getMessage()) for record in said] == [(logging.DEBUG, (
        "3D sync: the plan changed without an announcement (geometry 1); the quiet-time "
        "pass found and applied it"))]
    assert str(bed.item_id) not in said[0].getMessage()
    rig.assert_equals_a_from_scratch_apply()
    # the same edit ANNOUNCED is there at once and counts nothing
    rig.recorder.clear_calls()
    bed.metadata[METADATA_KEY] = 90.0
    rig.scene.note_plan_changed()
    assert rig.settle() == [BEGIN, ("replace_geometry", str(bed.item_id)), COMMIT]
    assert controller.unannounced_changes == 1


def test_a_write_that_neither_announces_nor_repaints_waits_for_the_next_repaint(
        canvas: CanvasView, qtbot) -> None:
    """The limit, stated: the net is started by a repaint. A write that tells nobody
    AND paints nothing is invisible to everything that follows the scene, until
    anything at all repaints it — a hover is enough."""
    rig = _net_rig(canvas, qtbot)
    controller, bed = rig.controller, rig.item
    bed.metadata[METADATA_KEY] = 75.0
    qtbot.wait(QUIET * 3)
    assert rig.recorder.ops() == [] and controller.unannounced_changes == 0
    bed.setSelected(True)                       # any repaint
    qtbot.wait(QUIET * 3)
    assert rig.recorder.ops() == [BEGIN, ("replace_geometry", str(bed.item_id)), COMMIT]
    assert controller.unannounced_changes == 1


def test_a_pass_for_an_announced_change_leaves_the_net_nothing_to_do(
        canvas: CanvasView, qtbot) -> None:
    """A repaint started the quiet timer; then an announced change runs its pass, and
    that pass read the whole plan: the timer is stopped, and the edit's own repaint —
    explained by its announcement — does not start it again."""
    rig = _net_rig(canvas, qtbot)
    controller, bed = rig.controller, rig.item
    snapshots, reconciled = controller.snapshot_count, controller.reconcile_count
    bed.update()
    _turns()
    rig.commands.execute(MoveItemsCommand([bed], QPointF(25.0, 0.0)))
    qtbot.wait(QUIET * 3)
    assert rig.recorder.ops() == [BEGIN, ("update_transform", str(bed.item_id)), COMMIT]
    assert controller.snapshot_count == snapshots + 1
    assert controller.reconcile_count == reconciled and rig.reports[-1].reconciled is False


def test_a_repaint_after_the_pass_of_its_announcement_starts_no_quiet_timer(
        canvas: CanvasView, qtbot) -> None:
    """A writer that nudges FIRST and repaints after (``note_plan_changed()``, then
    ``item.update()``): the pass is posted before the scene's queued ``changed``, runs
    first, and the repaint arrives with no pass owed. It is still explained — the
    revision moved since the last repaint — so it starts no quiet timer: an announced
    edit costs ONE snapshot, not a second one 400 ms later that finds nothing."""
    rig = _net_rig(canvas, qtbot)
    controller, bed = rig.controller, rig.item
    snapshots, reconciled = controller.snapshot_count, controller.reconcile_count
    bed.metadata[METADATA_KEY] = 75.0
    rig.scene.note_plan_changed()               # the pass is posted now …
    bed.update()                                # … the scene's changed after it
    _turns()
    assert controller.snapshot_count == snapshots + 1, "the announced pass ran"
    assert controller.idle, "the repaint after it was explained: no quiet timer"
    qtbot.wait(QUIET * 3)
    assert controller.snapshot_count == snapshots + 1
    assert controller.reconcile_count == reconciled and controller.unannounced_changes == 0


def test_an_unannounced_write_after_an_announcement_that_repainted_nothing_is_still_found(
        canvas: CanvasView, qtbot) -> None:
    """Scoped re-check P1-B: an announcement that repaints NOTHING (a typed height through
    its command; here the bare nudge) left "the revision moved since the last repaint"
    standing after its own pass, so the next UNANNOUNCED write's repaint read as
    explained — no quiet timer, and the write stayed out of 3D (measured: height 250
    in 3D against 777 in the plan after 1.5 s). The explanation now expires one turn
    after each pass: the write reaches 3D one quiet time later, and is counted."""
    rig = _net_rig(canvas, qtbot)
    controller, bed = rig.controller, rig.item
    rig.scene.note_plan_changed()               # announced, repaints nothing
    _turns()
    qtbot.waitUntil(lambda: controller.idle, timeout=5000)
    rig.recorder.clear_calls()
    bed.metadata[METADATA_KEY] = 777.0          # no command, no nudge …
    bed.update()                                # … a repaint only
    _turns()
    assert not controller.idle, "the repaint is unexplained: the quiet timer runs"
    qtbot.wait(QUIET * 3)
    assert rig.recorder.ops() == [BEGIN, ("replace_geometry", str(bed.item_id)), COMMIT]
    assert controller.unannounced_changes == 1


def test_a_quiet_time_cut_short_by_hiding_is_owed_when_3d_comes_back(
        canvas: CanvasView, qtbot) -> None:
    """An unannounced write was repainted and the quiet timer ran — then 3D was hidden
    before it fired, and nothing repainted while it was hidden. Coming back owes that
    look: the timer starts again, and the write reaches 3D one quiet time later."""
    rig = _net_rig(canvas, qtbot)
    controller, bed = rig.controller, rig.item
    bed.metadata[METADATA_KEY] = 75.0           # no command, no nudge …
    bed.update()                                # … a repaint only
    _turns()
    assert not controller.idle, "the quiet timer runs"
    controller.set_active(False)                # hidden before it fires
    qtbot.wait(QUIET * 3)
    assert rig.recorder.ops() == [] and controller.unannounced_changes == 0
    controller.set_active(True)                 # nothing was repainted in between
    qtbot.wait(QUIET * 3)
    assert rig.recorder.ops() == [BEGIN, ("replace_geometry", str(bed.item_id)), COMMIT]
    assert controller.unannounced_changes == 1


def test_the_net_does_not_run_while_3d_is_hidden_and_once_when_it_comes_back(
        canvas: CanvasView, qtbot) -> None:
    rig = _net_rig(canvas, qtbot)
    controller, bed = rig.controller, rig.item
    snapshots = controller.snapshot_count
    bed.update()
    _turns()                                    # the timer runs …
    controller.set_active(False)                # … and 3D is hidden before it fires
    bed.metadata[METADATA_KEY] = 75.0           # an unannounced edit while hidden
    bed.update()
    qtbot.wait(QUIET * 3)
    assert controller.snapshot_count == snapshots and rig.recorder.ops() == []
    assert controller.dirty is False, "a repaint is not a change of the plan"
    controller.set_active(True)
    _turns()
    assert controller.snapshot_count == snapshots, "coming back is not a pass either"
    qtbot.wait(QUIET * 3)
    assert controller.snapshot_count == snapshots + 1 and controller.unannounced_changes == 1
    assert rig.recorder.ops() == [BEGIN, ("replace_geometry", str(bed.item_id)), COMMIT]
    # hidden and shown with nothing repainted in between: nothing at all
    controller.set_active(False)
    controller.set_active(True)
    qtbot.wait(QUIET * 3)
    assert controller.snapshot_count == snapshots + 1


def test_a_scene_that_is_never_quiet_is_reconciled_after_the_longest_wait(
        canvas: CanvasView, qtbot, monkeypatch: pytest.MonkeyPatch) -> None:
    """The sun animated for minutes repaints every 200 ms: the quiet time never
    comes. After ``NET_MAX_WAIT_S`` of repaints the pass runs with the next turn."""
    import time as real_time
    import types

    now = [1000.0]
    monkeypatch.setattr(sync_controller, "time", types.SimpleNamespace(
        monotonic=lambda: now[0], perf_counter=real_time.perf_counter))
    rig = Rig(canvas, qtbot, quiet_ms=60_000)   # a quiet time that never comes in this test
    bed = rig.bed()
    rig.controller.set_active(True)
    rig.settle()
    controller = rig.controller
    snapshots = controller.snapshot_count
    for second in range(4):                     # four seconds of repaints: inside the wait
        now[0] = 1000.0 + second
        bed.update()
        _turns()
        qtbot.wait(20)
    assert controller.snapshot_count == snapshots
    now[0] = 1000.0 + sync_controller.NET_MAX_WAIT_S + 0.5
    bed.metadata[METADATA_KEY] = 75.0           # (unannounced, to see the pass apply it)
    bed.update()
    _turns()
    qtbot.wait(40)
    assert controller.snapshot_count == snapshots + 1 and rig.reports[-1].reconciled is True
    assert controller.unannounced_changes == 1
    now[0] += 1.0                               # the next run of repaints starts a new wait
    bed.update()
    _turns()
    qtbot.wait(40)
    assert controller.snapshot_count == snapshots + 1


def test_a_net_that_fires_while_an_announced_pass_is_on_its_way_stands_down(
        canvas: CanvasView, qtbot) -> None:
    """A controller whose pass waits LONGER than the quiet time (``tick_ms`` above it;
    the app's is 0): the quiet timer of an earlier repaint fires while an ANNOUNCED pass
    is still on its way. The net stands down — that pass reads everything — so the
    change is applied once, by its own pass, and never counted as one nobody announced."""
    scene = canvas.scene()
    bed = RectangleItem(400.0, 300.0, 300.0, 200.0, object_type=ObjectType.RAISED_BED,
                        layer_id=scene.active_layer.id)
    canvas.command_manager.execute(CreateItemCommand(scene, bed, "bed"))
    sink = RecordingSink()
    controller = Scene3DController(scene, SimClock(NOON), lambda: None, sink,
                                   quiet_ms=QUIET, tick_ms=QUIET * 4)
    controller.set_active(True)
    qtbot.waitUntil(lambda: controller.apply_count >= 1 and controller.idle, timeout=5000)
    sink.clear_calls()
    applies = controller.apply_count
    reconciled, snapshots = controller.reconcile_count, controller.snapshot_count
    bed.update()                                # an unexplained repaint: the quiet timer runs
    _turns()
    bed.metadata[METADATA_KEY] = 75.0
    scene.note_plan_changed()                   # announced; its pass waits QUIET * 4
    qtbot.waitUntil(lambda: controller.apply_count > applies and controller.idle, timeout=5000)
    assert sink.ops() == [BEGIN, ("replace_geometry", str(bed.item_id)), COMMIT]
    assert controller.snapshot_count == snapshots + 1, "one pass, not the net's and then its own"
    assert controller.reconcile_count == reconciled and controller.unannounced_changes == 0
    assert controller.last_tick is not None and controller.last_tick.reconciled is False
    controller.shutdown()


def test_a_scene_that_announces_nothing_is_kept_in_step_by_the_net_alone(qtbot) -> None:
    """A plain ``QGraphicsScene`` has no plan revision. The controller still follows
    it — late by the quiet time, and every edit counted as unannounced."""
    scene = QGraphicsScene()
    scene.setSceneRect(QRectF(0.0, 0.0, 5000.0, 3000.0))
    bed = RectangleItem(400.0, 300.0, 300.0, 200.0, object_type=ObjectType.RAISED_BED)
    scene.addItem(bed)
    sink = RecordingSink()
    controller = Scene3DController(scene, SimClock(NOON), lambda: None, sink, quiet_ms=QUIET)
    controller.set_active(True)
    qtbot.wait(QUIET * 3)
    assert sink.item_ids() == (str(bed.item_id),)
    sink.clear_calls()
    bed.setPos(bed.pos() + QPointF(50.0, 0.0))
    _turns()
    assert sink.ops() == []
    qtbot.wait(QUIET * 3)
    assert sink.ops() == [BEGIN, ("update_transform", str(bed.item_id)), COMMIT]
    assert controller.unannounced_changes == 1
    controller.shutdown()


def test_a_failing_pass_is_not_tried_again_by_a_repaint_and_says_so_once(
        canvas: CanvasView, qtbot, caplog: pytest.LogCaptureFixture) -> None:
    """An engine that is gone for good: every change of the plan tries again (nothing
    is lost) — a repaint does not. And the log gets ONE ERROR line per distinct failure
    of the outage, not two per failed pass; the same failure again is a DEBUG line. The
    next pass that goes through ends the outage, and a new one is said again."""
    sink = FailingSink()
    rig = _net_rig(canvas, qtbot, sink=sink)
    controller, bed = rig.controller, rig.item
    errors: list[str] = []
    controller.failed.connect(errors.append)
    sink.fail_on, sink.failures_left = "begin", 10**6
    with caplog.at_level(logging.DEBUG, logger=LOGGER):
        for index in range(5):
            rig.commands.execute(MoveItemsCommand([bed], QPointF(1.0 + index, 0.0)))
            rig.settle()
        lines, debug = _own_records(caplog)
        assert [line.split(" (RuntimeError: ")[0] for line in lines] == [
            "3D sync: a pass failed; resetting the 3D scene and applying again",
            "3D sync: the 3D scene could not be rebuilt"], "two lines for five failed passes"
        again = [record.getMessage() for record in debug if record.getMessage().endswith("- again")]
        # the four passes after the first find the sync refusing every apply (it knows
        # an engine call failed) and go straight to the rebuild — which fails the same way
        assert len(again) == 4 and all("could not be rebuilt" in line for line in again)
        assert len(errors) == 5, "every change of the plan tried again"

        reconciled = controller.reconcile_count
        for _ in range(5):                      # repaints, and the quiet time after them
            bed.update()
            _turns()
        qtbot.wait(QUIET * 3)
        assert len(errors) == 5 and controller.reconcile_count == reconciled, (
            "a repaint is no reason to try a failing pass again")
        assert controller.dirty is True

        sink.failures_left = 0                  # the engine is back
        rig.commands.execute(MoveItemsCommand([bed], QPointF(1.0, 0.0)))
        rig.settle()
        assert controller.last_error is None
        rig.assert_equals_a_from_scratch_apply()

        caplog.clear()
        sink.failures_left = 2                  # … and gone again: a NEW outage
        rig.commands.execute(MoveItemsCommand([bed], QPointF(1.0, 0.0)))
        rig.settle()
        lines, _debug = _own_records(caplog)
        assert len(lines) == 2, "said again: the outage before it had ended"


def test_a_failure_that_recovers_every_time_is_said_once_too(
        canvas: CanvasView, qtbot, caplog: pytest.LogCaptureFixture) -> None:
    """A sink that fails every move and recovers through the reset: each pass goes
    through in the end, but not CLEANLY — the outage is not over, one line says it."""
    sink = FailingSink()
    rig = _net_rig(canvas, qtbot, sink=sink)
    bed = rig.item
    with caplog.at_level(logging.DEBUG, logger=LOGGER):
        for index in range(4):
            sink.fail_on, sink.failures_left = "update_transform", 1
            rig.commands.execute(MoveItemsCommand([bed], QPointF(1.0 + index, 0.0)))
            rig.settle()
        lines, _debug = _own_records(caplog)
    assert rig.controller.recovery_count == 4
    assert len(lines) == 1 and "resetting the 3D scene" in lines[0]


# ── G9: the sim clock ────────────────────────────────────────────────────────


def test_a_time_change_moves_the_light_and_takes_no_snapshot(canvas: CanvasView, qtbot) -> None:
    rig = Rig(canvas, qtbot, location=dict(BERLIN))
    rig.bed()
    rig.controller.set_active(True)
    rig.settle()
    snapshots, applies = rig.controller.snapshot_count, rig.controller.apply_count

    rig.clock.set_time_of_day(time(17, 30))
    assert rig.settle() == [BEGIN, SUN, COMMIT]
    assert (rig.controller.snapshot_count, rig.controller.apply_count) == (snapshots, applies)
    assert rig.controller.light_count == 1
    expected = solar_position(BERLIN["latitude"], BERLIN["longitude"], rig.clock.utc)
    sun = rig.recorder.sun
    assert sun == SunState.at_place(BERLIN["latitude"], BERLIN["longitude"], rig.clock.utc)
    assert (sun.elevation_deg, sun.azimuth_deg) == (expected.elevation_deg, expected.azimuth_deg)
    assert sun.moon is not None, "#806: the moon of the same instant rides along"
    assert rig.reports[-1].snapshot is False


def test_time_changes_faster_than_passes_are_one_light_update(canvas: CanvasView, qtbot) -> None:
    rig = Rig(canvas, qtbot, location=dict(BERLIN))
    rig.controller.set_active(True)
    rig.settle()
    for minute in range(30):
        rig.clock.set_time_of_day(time(13, minute))
    assert rig.settle() == [BEGIN, SUN, COMMIT]
    assert rig.controller.light_count == 1


def test_without_a_location_the_documented_default_sun_is_sent_once(rig: Rig) -> None:
    rig.controller.set_active(True)
    rig.settle()
    assert rig.recorder.sun == NO_LOCATION_SUN == SunState(50.0, 180.0)   # FR-SUN-06
    rig.clock.set_time_of_day(time(18, 0))
    assert rig.settle() == [], "the same sun again is not sent"
    rig.location = dict(BERLIN)
    rig.controller.refresh_sun()
    assert rig.settle() == [BEGIN, SUN, COMMIT]


def test_a_date_change_regrows_the_dated_plants_and_nothing_else(canvas: CanvasView, qtbot) -> None:
    """Gate G9. An apple tree measured on its planting day grows with the plan date; a
    tomato planted next May has not been planted yet and a bed never grows."""
    rig = Rig(canvas, qtbot, location=dict(BERLIN))
    bed = rig.bed(2000.0, 1500.0)
    apple = drop(canvas, "TREE:species=apple tree", QPointF(900.0, 700.0))
    apple.metadata["plant_instance"] = {
        "planting_date": "2024-04-01", "current_height_cm": 180.0, "current_spread_cm": 120.0}
    spruce = drop(canvas, "TREE:species=spruce", QPointF(3000.0, 700.0))   # no planting date
    rig.controller.set_active(True)
    rig.settle()
    snapshots = rig.controller.snapshot_count

    rig.clock.set_date(date(2027, 6, 21))
    calls = rig.settle()
    assert calls == [BEGIN, ("replace_geometry", str(apple.item_id)), SUN, COMMIT]
    assert rig.controller.snapshot_count == snapshots + 1
    assert {str(bed.item_id), str(spruce.item_id)} <= set(rig.recorder.item_ids())
    rig.assert_equals_a_from_scratch_apply()


def test_an_animated_date_never_queues_more_than_one_regrow(canvas: CanvasView, qtbot) -> None:
    rig = Rig(canvas, qtbot)
    apple = drop(canvas, "TREE:species=apple tree", QPointF(900.0, 700.0))
    apple.metadata["plant_instance"] = {
        "planting_date": "2024-04-01", "current_height_cm": 180.0, "current_spread_cm": 120.0}
    rig.controller.set_active(True)
    rig.settle()
    snapshots = rig.controller.snapshot_count
    for day in range(1, 29):
        rig.clock.set_date(date(2027, 2, day))
    calls = rig.settle()
    assert rig.controller.snapshot_count == snapshots + 1
    assert calls == [BEGIN, ("replace_geometry", str(apple.item_id)), COMMIT]


def _dated_apple(canvas: CanvasView) -> Any:
    apple = drop(canvas, "TREE:species=apple tree", QPointF(900.0, 700.0))
    apple.metadata["plant_instance"] = {
        "planting_date": "2024-04-01", "current_height_cm": 180.0, "current_spread_cm": 120.0}
    return apple


def _regrowths(rig: Rig, item_id: str) -> int:
    return sum(1 for report in rig.reports if item_id in report.changes.geometry)


def _until_idle(rig: Rig) -> None:
    rig.qtbot.waitUntil(lambda: rig.controller.idle, timeout=5000)
    rig.qtbot.wait(20)


def test_a_date_held_down_regrows_at_once_and_once_more_on_its_last_day(
        canvas: CanvasView, qtbot, monkeypatch: pytest.MonkeyPatch) -> None:
    """DATE PLAYBACK (L1.9, #531): the first change of a date regrows at once; changes
    within ``DATE_REGROW_MIN_MS`` after it only move the light, and ONE trailing
    regrowth shows the last day — never the day before it.

    Deterministic (#542): the controller's monotonic clock stays fixed so every
    follow-up step defers whatever the runner's load is. Fire the trailing
    regrowth by hand instead of waiting out a wall-clock timer.
    """
    now = [10.0]
    monkeypatch.setattr(sync_controller, "time", SimpleNamespace(
        monotonic=lambda: now[0], perf_counter=sync_controller.time.perf_counter))
    rig = Rig(canvas, qtbot, location=dict(BERLIN))
    apple = _dated_apple(canvas)
    rig.controller.set_active(True)
    _until_idle(rig)
    rig.reports.clear()
    light, snapshots = rig.controller.light_count, rig.controller.snapshot_count
    # Qt owns a different clock from monotonic. Keep its real timer alive but
    # prevent delivery during a slow processEvents loop (the test timeout is
    # 180 s); record the product's requested delay before postponing delivery.
    requested_delays: list[int] = []
    start_timer = rig.controller._date_timer.start

    def book_trailing(interval_ms: int) -> None:
        requested_delays.append(interval_ms)
        start_timer(2_147_483_647)

    monkeypatch.setattr(rig.controller._date_timer, "start", book_trailing)

    rig.clock.set_date(date(2027, 3, 1))                # the first step: a regrowth at once
    rig.qtbot.waitUntil(lambda: _regrowths(rig, str(apple.item_id)) == 1, timeout=5000)
    qtbot.waitUntil(lambda: rig.controller.idle, timeout=5000)
    for day in range(2, 29):                              # the key repeats: 27 more steps
        rig.clock.set_date(date(2027, 3, day))
        QApplication.processEvents()                      # each step's light-only pass
    assert rig.controller.date_deferrals == 27
    assert requested_delays == [sync_controller.DATE_REGROW_MIN_MS]
    assert rig.controller.light_count >= light + 1, "the light follows the steps"
    assert rig.controller._date_timer.isActive(), "the trailing regrowth is booked"
    # Consume the booked timer as Qt would, at the controlled interval boundary.
    rig.controller._date_timer.stop()
    now[0] += sync_controller.DATE_REGROW_MIN_MS / 1000.0
    rig.controller._regrow_if_the_date_moved()
    _until_idle(rig)
    assert _regrowths(rig, str(apple.item_id)) == 2, "the first day and the last one"
    assert rig.controller.snapshot_count == snapshots + 2
    assert rig.controller._pass_date == date(2027, 3, 28)
    assert rig.controller.sync.sun == SunState.at_place(
        BERLIN["latitude"], BERLIN["longitude"], rig.clock.utc)
    rig.assert_equals_a_from_scratch_apply()


def test_a_recorded_tour_regrows_every_date_it_shows_without_the_interval(
        canvas: CanvasView, qtbot, monkeypatch: pytest.MonkeyPatch) -> None:
    """#804: a tour being recorded moves the date only after the last frame was taken, one
    date per frame. With ``pace_regrowth`` off every change regrows at once - no deferral,
    no trailing timer - so each frame shows its own date's plants and its own sun. The clock
    is held still (as above): with the interval on, every one of these steps would defer."""
    now = [10.0]
    monkeypatch.setattr(sync_controller, "time", SimpleNamespace(
        monotonic=lambda: now[0], perf_counter=sync_controller.time.perf_counter))
    rig = Rig(canvas, qtbot, location=dict(BERLIN))
    apple = _dated_apple(canvas)
    rig.controller.set_active(True)
    _until_idle(rig)
    rig.controller.pace_regrowth = False
    rig.reports.clear()
    for day in range(1, 7):
        rig.clock.set_date(date(2027, 3, day))
        _until_idle(rig)
        assert rig.controller._pass_date == date(2027, 3, day), "the frame's own date"
        assert not rig.controller._date_timer.isActive()
    assert _regrowths(rig, str(apple.item_id)) == 6
    assert rig.controller.date_deferrals == 0
    assert rig.controller.sync.sun == SunState.at_place(
        BERLIN["latitude"], BERLIN["longitude"], rig.clock.utc)
    rig.assert_equals_a_from_scratch_apply()
    rig.controller.pace_regrowth = True   # the interval is back for the next held key
    now[0] += sync_controller.DATE_REGROW_MIN_MS / 1000.0
    rig.clock.set_date(date(2027, 3, 7))                  # at once, as ever ...
    _until_idle(rig)
    rig.clock.set_date(date(2027, 3, 8))                  # ... and the next one waits
    QApplication.processEvents()
    assert rig.controller.date_deferrals == 1
    rig.controller._date_timer.stop()


def test_a_trailing_regrowth_that_finds_its_day_already_shown_takes_no_snapshot(
        canvas: CanvasView, qtbot) -> None:
    """28 steps inside one turn: the posted pass reads the 28th day, so the trailing
    check finds nothing to do — one snapshot in all (the pre-L1.9 bound holds)."""
    rig = Rig(canvas, qtbot)
    apple = _dated_apple(canvas)
    rig.controller.set_active(True)
    _until_idle(rig)
    rig.reports.clear()
    snapshots = rig.controller.snapshot_count
    for day in range(1, 29):
        rig.clock.set_date(date(2027, 2, day))
    _until_idle(rig)
    assert rig.controller.snapshot_count == snapshots + 1
    assert _regrowths(rig, str(apple.item_id)) == 1
    assert rig.controller._pass_date == date(2027, 2, 28)


@pytest.mark.parametrize("clock_origin", [10.0, 1000.0, 100_000.0])
def test_a_noop_trailing_check_stamps_nothing_so_the_next_pick_applies_at_once(
        canvas: CanvasView, qtbot, monkeypatch: pytest.MonkeyPatch, clock_origin: float) -> None:
    """#542: the trailing check stamped ``_regrown_at`` even when it found nothing
    to regrow — so a single deliberate date pick made within the interval after
    it was deferred instead of applied at once. Only an actual regrowth may
    stamp the time."""
    now = [clock_origin]
    # Replace only the controller's module binding: pytest-qt's real-time waits
    # and the pipeline's performance measurements must retain their real clocks.
    monkeypatch.setattr(sync_controller, "time", SimpleNamespace(
        monotonic=lambda: now[0], perf_counter=sync_controller.time.perf_counter))
    rig = Rig(canvas, qtbot)
    apple = _dated_apple(canvas)
    rig.controller.set_active(True)
    _until_idle(rig)
    rig.controller._regrown_at = clock_origin - 1.0
    previous_stamp = rig.controller._regrown_at
    snapshots = rig.controller.snapshot_count
    rig.reports.clear()

    rig.controller._regrow_if_the_date_moved()
    assert rig.controller._regrown_at == previous_stamp, "a no-op check stamps nothing"
    assert rig.controller._records_dirty is False

    # The public date signal must admit the next deliberate pick immediately.
    rig.clock.set_date(date(2027, 6, 15))
    assert rig.controller._regrown_at == now[0]
    assert rig.controller.date_deferrals == 0
    assert not rig.controller._date_timer.isActive()
    assert rig.controller._records_dirty is True
    _until_idle(rig)
    assert rig.controller.snapshot_count == snapshots + 1
    assert _regrowths(rig, str(apple.item_id)) == 1
    assert rig.controller._pass_date == date(2027, 6, 15)

    # A genuine trailing regrowth still stamps and applies the final day.
    rig.clock.set_date(date(2027, 6, 16))
    assert rig.controller._date_timer.isActive()
    rig.controller._date_timer.stop()
    now[0] += sync_controller.DATE_REGROW_MIN_MS / 1000.0
    rig.controller._regrow_if_the_date_moved()
    assert rig.controller._regrown_at == now[0], "a real trailing regrowth stamps"
    _until_idle(rig)
    assert rig.controller.snapshot_count == snapshots + 2
    assert _regrowths(rig, str(apple.item_id)) == 2
    assert rig.controller._pass_date == date(2027, 6, 16)


def test_a_date_that_changes_while_3d_is_hidden_is_one_catch_up_and_no_timer(
        canvas: CanvasView, qtbot) -> None:
    rig = Rig(canvas, qtbot)
    apple = _dated_apple(canvas)
    rig.controller.set_active(True)
    _until_idle(rig)
    rig.clock.set_date(date(2027, 5, 1))
    rig.clock.set_date(date(2027, 5, 2))                 # booked: a trailing regrowth
    QApplication.processEvents()
    rig.controller.set_active(False)                     # hidden before it is due
    assert rig.controller._date_timer.isActive() is False
    for day in range(3, 20):
        rig.clock.set_date(date(2027, 5, day))
    assert rig.controller._date_timer.isActive() is False, "hidden: flags only"
    rig.reports.clear()
    rig.controller.set_active(True)
    _until_idle(rig)
    assert _regrowths(rig, str(apple.item_id)) == 1
    assert rig.controller._pass_date == date(2027, 5, 19)


FIRST_DAY, ONE_DAY = date(2028, 1, 1), timedelta(days=1)


@pytest.mark.perf
@pytest.mark.parametrize("interval_ms", [sync_controller.DATE_REGROW_MIN_MS, 0])
def test_a_held_date_key_regrows_at_most_once_per_interval(
        canvas: CanvasView, qtbot, monkeypatch: pytest.MonkeyPatch, interval_ms: int) -> None:
    """#531, wall clock: an arrow key held in the date field for two seconds (a step every
    33 ms, Windows' repeat rate). With the product's interval the dated plant regrows at
    most once per interval plus the first and the last; with no interval (the control,
    the behaviour before L1.9) it regrows on every step."""
    import time as wall

    monkeypatch.setattr(sync_controller, "DATE_REGROW_MIN_MS", interval_ms)
    rig = Rig(canvas, qtbot, location=dict(BERLIN))
    apple = _dated_apple(canvas)
    rig.controller.set_active(True)
    _until_idle(rig)
    rig.reports.clear()
    steps = 60
    started = wall.perf_counter()
    for step in range(steps):
        rig.clock.set_date(FIRST_DAY + ONE_DAY * step)
        qtbot.wait(33)
    held_s = wall.perf_counter() - started
    _until_idle(rig)
    regrowths = _regrowths(rig, str(apple.item_id))
    if interval_ms == 0:
        assert regrowths == steps
    else:
        assert regrowths <= held_s * 1000.0 / interval_ms + 2, (regrowths, held_s)
        assert regrowths < steps / 4
    assert rig.controller._pass_date == FIRST_DAY + ONE_DAY * (steps - 1)
    rig.assert_equals_a_from_scratch_apply()


def test_a_destroyed_controller_is_never_called_again(canvas: CanvasView, qtbot) -> None:
    """Gate G9, third part — through the real clock and the real scene."""
    rig = Rig(canvas, qtbot, location=dict(BERLIN))
    bed = rig.bed()
    rig.controller.set_active(True)
    rig.settle()
    sip.delete(rig.controller)
    rig.clock.set_date(date(2027, 1, 1))          # would raise from inside the dead slot
    rig.clock.set_time_of_day(time(9, 0))
    bed.setPos(bed.pos() + QPointF(5.0, 0.0))
    rig.qtbot.wait(50)
    assert rig.recorder.ops() == []
    assert rig.clock.date_changed.receiver_count() == 0
    assert rig.clock.instant_changed.receiver_count() == 0


# ── a new document ───────────────────────────────────────────────────────────


def test_a_document_change_is_a_plain_apply_and_announces_the_document_once(
        rig: Rig, monkeypatch: pytest.MonkeyPatch) -> None:
    cleared: list[int] = []
    monkeypatch.setattr(plants, "clear_shape_cache", lambda: cleared.append(1))
    shown: list[int] = []
    rig.controller.document_shown.connect(lambda: shown.append(1))
    old = rig.bed()
    rig.controller.set_active(True)
    rig.settle()
    assert shown == [1], "the first pass shows a document"

    rig.scene.clear()                      # what "new plan" and "open" do
    rig.scene.resize_canvas(2000.0, 1000.0)
    new = rig.bed(100.0, 100.0)
    rig.controller.document_changed()
    calls = rig.settle()
    assert cleared == [1]
    assert ("clear", None) not in calls, "a document change is not a reset"
    assert calls == [BEGIN, ("remove", str(old.item_id)), ("add", str(new.item_id)), GROUND, COMMIT]
    assert shown == [1, 1]
    rig.commands.execute(MoveItemsCommand([new], QPointF(10.0, 0.0)))
    rig.settle()
    assert shown == [1, 1], "an edit never announces a document"
    assert rig.controller.plan_bounds() == Bounds.of_plan(2000.0, 1000.0, 40.0)


def test_a_document_changed_while_hidden_is_announced_when_3d_comes_back(rig: Rig) -> None:
    shown: list[int] = []
    rig.controller.document_shown.connect(lambda: shown.append(1))
    rig.controller.set_active(True)
    rig.settle()
    rig.controller.set_active(False)
    rig.controller.document_changed()
    rig.controller.document_changed()      # opened twice while hidden: still one document
    rig.settle()
    assert shown == [1]
    rig.controller.set_active(True)
    rig.settle()
    assert shown == [1, 1]


# ── failures: contained, logged, recovered ───────────────────────────────────


class FailingSink:
    """A sink that raises on a chosen call — the engine failing in mid-transaction."""

    def __init__(self) -> None:
        self.inner = RecordingSink()
        self.fail_on: str | None = None
        self.failures_left = 0

    def __getattr__(self, name: str) -> Any:
        target = getattr(self.inner, name)
        if not callable(target) or name != self.fail_on:
            return target

        def call(*arguments: Any, **options: Any) -> Any:
            if self.failures_left > 0:
                self.failures_left -= 1
                raise RuntimeError(f"the engine refused {name}()")
            return target(*arguments, **options)

        return call


def test_a_reset_tells_the_forge_that_the_sink_is_stale(qtbot) -> None:
    """#718: a reset forgets every Model; a forge completion still in flight must be
    dropped, so the workspace is told to clear its queue."""
    scene = QGraphicsScene()
    scene.setSceneRect(QRectF(0.0, 0.0, 5000.0, 3000.0))
    sink = RecordingSink()
    controller = Scene3DController(scene, SimClock(NOON), lambda: None, sink, quiet_ms=QUIET)
    resets: list[int] = []
    controller.scene_reset.connect(lambda: resets.append(1))
    controller.reset()
    assert resets == [1]
    controller.shutdown()


def test_a_sink_that_fails_is_reset_and_reapplied_and_nothing_reaches_the_event_loop(
        canvas: CanvasView, qtbot, caplog: pytest.LogCaptureFixture) -> None:
    sink = FailingSink()
    rig = Rig(canvas, qtbot, sink=sink)
    resets: list[int] = []
    rig.controller.scene_reset.connect(lambda: resets.append(1))
    bed = rig.bed()
    rig.controller.set_active(True)
    rig.settle()

    sink.fail_on, sink.failures_left = "update_transform", 1
    with caplog.at_level(logging.ERROR):
        rig.commands.execute(MoveItemsCommand([bed], QPointF(50.0, 0.0)))
        calls = rig.settle()
    assert rig.controller.recovery_count == 1
    assert resets == [1], "the forge queue belongs to the old scene"
    assert ("clear", None) in calls                       # the recovery goes through the protocol
    assert calls[-4:] == [("add", str(bed.item_id)), GROUND, SUN, COMMIT]
    assert rig.reports[-1].recovered is True
    assert rig.controller.last_error is None and rig.controller.sync.poisoned is False
    assert any("resetting the 3D scene" in record.message for record in caplog.records)
    rig.assert_equals_a_from_scratch_apply()


def test_a_sink_that_keeps_failing_is_given_up_for_this_pass_and_tried_again_later(
        canvas: CanvasView, qtbot) -> None:
    sink = FailingSink()
    rig = Rig(canvas, qtbot, sink=sink)
    errors: list[str] = []
    rig.controller.failed.connect(errors.append)
    bed = rig.bed()
    rig.controller.set_active(True)
    rig.settle()

    sink.fail_on, sink.failures_left = "begin", 2          # the pass and its recovery
    rig.commands.execute(MoveItemsCommand([bed], QPointF(50.0, 0.0)))
    rig.settle()
    assert len(errors) == 1 and "could not be rebuilt" in errors[0]
    assert rig.controller.last_error == errors[0]
    assert rig.controller.dirty is True, "nothing was lost: the next change tries again"

    rig.commands.execute(MoveItemsCommand([bed], QPointF(1.0, 0.0)))   # the engine is back
    rig.settle()
    assert rig.controller.last_error is None
    rig.assert_equals_a_from_scratch_apply()


def test_a_poisoned_sync_is_recovered_by_the_next_pass(
        rig: Rig, caplog: pytest.LogCaptureFixture) -> None:
    bed = rig.bed()
    rig.controller.set_active(True)
    rig.settle()
    with pytest.raises(SinkProtocolError):                 # somebody broke the protocol …
        rig.controller.sync._transact(lambda: rig.recorder.remove("nobody"))
    assert rig.controller.sync.poisoned is True
    rig.recorder.clear_calls()
    with caplog.at_level(logging.DEBUG, logger=LOGGER):
        rig.commands.execute(MoveItemsCommand([bed], QPointF(5.0, 0.0)))
        calls = rig.settle()
    assert rig.controller.recovery_count == 1 and calls[0] == ("clear", None)
    assert rig.controller.sync.poisoned is False
    rig.assert_equals_a_from_scratch_apply()
    # the pass does not run into the sync's refusal first: it rebuilds, and — nobody
    # having logged the failed call — says once why
    lines, _debug = _own_records(caplog)
    assert lines == ["3D sync: the 3D scene was left in an unknown state by a failed engine "
                     "call; rebuilding it"]
    assert rig.reports[-1].recovered is True


def test_reset_after_the_engine_scene_was_rebuilt_sends_everything_again(rig: Rig) -> None:
    bed = rig.bed()
    rig.controller.set_active(True)
    rig.settle()
    rig.controller.reset()
    calls = rig.settle()
    assert calls == [("clear", None), BEGIN, ("add", str(bed.item_id)), GROUND, SUN, COMMIT]


# ── what 3D could not build ──────────────────────────────────────────────────


def test_an_item_the_record_layer_refuses_is_reported_and_fixing_it_clears_the_report(
        rig: Rig) -> None:
    changed: list[int] = []
    rig.controller.problems_changed.connect(lambda: changed.append(rig.controller.problem_count))
    good, bad = rig.bed(), rig.bed(1500.0, 1500.0)
    bad.metadata[METADATA_KEY] = float("inf")              # a height nobody can build
    rig.controller.set_active(True)
    rig.settle()
    assert [(s.item_id, s.kind, s.reason) for s in rig.controller.skipped] == [
        (str(bad.item_id), "RAISED_BED", SkipReason.OUT_OF_RANGE)]
    assert rig.controller.problem_count == 1 and changed == [1]
    assert rig.recorder.item_ids() == (str(good.item_id),), "the rest of the plan is shown"

    rig.commands.execute(MoveItemsCommand([good], QPointF(5.0, 0.0)))
    rig.settle()
    assert changed == [1], "the same report again is not news"

    bad.metadata[METADATA_KEY] = 80.0                      # the user fixes it
    rig.commands.stack_changed.emit()
    rig.settle()
    assert rig.controller.skipped == () and changed == [1, 0]
    assert set(rig.recorder.item_ids()) == {str(good.item_id), str(bad.item_id)}


def test_a_builder_that_fails_is_reported_too(canvas: CanvasView, qtbot) -> None:
    registry = production_registry()

    def broken(record: Record) -> tuple:
        raise ValueError(f"cannot build {record.kind}")

    registry.register("RAISED_BED", broken, replace=True)
    rig = Rig(canvas, qtbot, registry=registry)
    bed = rig.bed()
    rig.controller.set_active(True)
    rig.settle()
    failure = rig.controller.failures[str(bed.item_id)]
    assert (failure.kind, failure.error_type) == ("RAISED_BED", "ValueError")
    assert rig.controller.problem_count == 1
    assert rig.recorder.item(str(bed.item_id)).parts == ()   # shown without a solid


# ── the ground seam (L1.5) ───────────────────────────────────────────────────


def test_the_ground_stage_sees_both_snapshots_and_its_ground_rides_the_transaction(
        rig: Rig) -> None:
    seen: list[tuple[list[str], list[str], float, float]] = []

    def stage(previous: Any, records: Any, width: float, depth: float) -> GroundSpec:
        seen.append((list(previous), list(records), width, depth))
        return GroundSpec(width / 2.0, depth / 2.0)        # anything a baker decides

    bed = rig.bed()
    rig.controller.set_active(True)
    rig.settle()
    rig.controller.set_ground_stage(stage)
    assert rig.settle() == [BEGIN, GROUND, COMMIT]
    assert seen == [([str(bed.item_id)], [str(bed.item_id)], 5000.0, 3000.0)]
    assert rig.recorder.ground == GroundSpec(2500.0, 1500.0)

    second = rig.bed(2000.0, 2000.0)
    assert rig.settle() == [BEGIN, ("add", str(second.item_id)), COMMIT]
    # the pass that added it was handed "what the engine holds" and "what it will hold"
    both = [str(bed.item_id), str(second.item_id)]
    assert ([str(bed.item_id)], both, 5000.0, 3000.0) in seen
    assert seen[-1][1] == both

    rig.controller.set_ground_stage(None)
    assert rig.settle() == [BEGIN, GROUND, COMMIT]
    assert rig.recorder.ground == GroundSpec(5000.0, 3000.0)
    assert plain_ground({}, {}, 12.0, 34.0) == GroundSpec(12.0, 34.0)


def test_a_ground_stage_that_raises_does_not_blank_the_garden(
        rig: Rig, caplog: pytest.LogCaptureFixture) -> None:
    def broken(*_arguments: Any) -> GroundSpec:
        raise RuntimeError("the baker fell over")

    bed = rig.bed()
    rig.controller.set_ground_stage(broken)
    rig.controller.set_active(True)
    with caplog.at_level(logging.ERROR):
        calls = rig.settle()
    assert calls == [BEGIN, ("add", str(bed.item_id)), GROUND, SUN, COMMIT]
    assert rig.recorder.ground == GroundSpec(5000.0, 3000.0)
    assert any("ground stage failed" in record.message for record in caplog.records)
    assert rig.controller.recovery_count == 0


def test_after_a_reset_the_ground_stage_is_told_that_nothing_is_in_the_engine(
        canvas: CanvasView, qtbot) -> None:
    sink = FailingSink()
    rig = Rig(canvas, qtbot, sink=sink)
    previous_seen: list[list[str]] = []

    def stage(previous: Any, _records: Any, width: float, depth: float) -> GroundSpec:
        previous_seen.append(list(previous))
        return GroundSpec(width, depth)

    bed = rig.bed()
    rig.controller.set_ground_stage(stage)
    rig.controller.set_active(True)
    rig.settle()
    sink.fail_on, sink.failures_left = "update_transform", 1
    rig.commands.execute(MoveItemsCommand([bed], QPointF(50.0, 0.0)))
    rig.settle()
    assert previous_seen[-2:] == [[str(bed.item_id)], []]


def test_a_ground_made_in_slices_asks_for_the_next_pass_from_inside_the_pass(rig: Rig) -> None:
    """A bake may stop at a time budget and leave tiles for later (the ground story's
    contract): the pass that hands the ground to the engine can be asked for again from
    INSIDE the pass — nothing here builds on "one pass paints the whole ground". Each
    slice is a pass of its own turn of the event loop, the ground rides its
    transaction, no geometry is sent again, and the asking ends when the work does."""
    slices_left = [4]
    widths: list[float] = []

    def stage(previous: Any, records: Any, width: float, depth: float) -> GroundSpec:
        if slices_left[0] > 0:
            slices_left[0] -= 1
            rig.controller.mark_dirty()                    # "I have work left"
        painted = 4 - slices_left[0]
        widths.append(float(painted))
        assert list(previous) == list(records) or painted == 1, "the plan did not change between slices"
        return GroundSpec(width + painted, depth)          # the ground as far as it is painted

    bed = rig.bed()
    rig.controller.set_ground_stage(stage)
    rig.controller.set_active(True)
    turns: list[int] = []
    rig.controller.applied.connect(lambda _report: turns.append(rig.controller.snapshot_count))
    rig.qtbot.waitUntil(lambda: slices_left[0] == 0 and not rig.controller.dirty, timeout=3000)
    calls = rig.settle()
    assert widths == [1.0, 2.0, 3.0, 4.0, 4.0], "four slices, then one pass that asked for no more"
    assert turns == [1, 2, 3, 4, 5], "one pass per slice, each a pass of its own"
    assert calls == [BEGIN, ("add", str(bed.item_id)), GROUND, SUN, COMMIT,
                     BEGIN, GROUND, COMMIT, BEGIN, GROUND, COMMIT, BEGIN, GROUND, COMMIT]
    assert rig.recorder.ground == GroundSpec(5004.0, 3000.0)
    assert rig.settle() == [], "and then it is quiet: nobody is asked for ever"


# ── security add-on: a failure never writes a log line of its own (§8.11) ────

FORGED = "\n2026-10-12 00:00:00 ERROR root: FORGED LINE"
LOGGER = "open_garden_planner.ui.view3d.sync_controller"


def _own_records(caplog: pytest.LogCaptureFixture) -> tuple[list[str], list[logging.LogRecord]]:
    """The controller's records: the ones the log file keeps (WARNING and above) as
    their messages, each checked to be ONE line without a traceback; and the DEBUG ones."""
    ours = [record for record in caplog.records if record.name == LOGGER]
    kept = [record for record in ours if record.levelno >= logging.WARNING]
    for record in kept:
        assert record.exc_info is None and record.exc_text is None, record.getMessage()
        assert len(record.getMessage().splitlines()) == 1, record.getMessage()
    return ([record.getMessage() for record in kept],
            [record for record in ours if record.levelno == logging.DEBUG])


def test_a_plan_that_cannot_be_read_is_one_log_line(
        rig: Rig, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    def unreadable(*_arguments: Any, **_options: Any) -> dict:
        raise RuntimeError("item 'x'" + FORGED)

    monkeypatch.setattr(sync_controller, "snapshot_steps", unreadable)
    errors: list[str] = []
    rig.controller.failed.connect(errors.append)
    with caplog.at_level(logging.DEBUG, logger=LOGGER):
        rig.controller.set_active(True)
        rig.settle()
    lines, debug = _own_records(caplog)
    assert lines == ["3D sync: the plan could not be read for the 3D view (RuntimeError: "
                     "item 'x' 2026-10-12 00:00:00 ERROR root: FORGED LINE)"]
    assert len(debug) == 1 and debug[0].exc_info is not None, "the traceback: at DEBUG only"
    # what travels on (a signal, a property) is one harmless line as well
    assert errors == [rig.controller.last_error] and len(errors[0].splitlines()) == 1


@pytest.mark.parametrize(("fail_on", "failures", "expected"), [
    ("update_transform", 1, ["a pass failed; resetting the 3D scene and applying again"]),
    ("begin", 2, ["a pass failed; resetting the 3D scene and applying again",
                  "the 3D scene could not be rebuilt"]),
])
def test_an_engine_error_that_quotes_the_plan_is_one_log_line_per_event(
        canvas: CanvasView, qtbot, caplog: pytest.LogCaptureFixture, fail_on: str,
        failures: int, expected: list[str]) -> None:
    """A sink error names the item it failed on — an id read from the plan file."""

    class Quoting(FailingSink):
        def __getattr__(self, name: str) -> Any:
            call = super().__getattr__(name)
            if name != self.fail_on or not callable(call):
                return call

            def raising(*arguments: Any, **options: Any) -> Any:
                try:
                    return call(*arguments, **options)
                except RuntimeError as error:
                    raise RuntimeError(f"{error} for item 'x'{FORGED}\N{LINE SEPARATOR}and more") from None

            return raising

    sink = Quoting()
    rig = Rig(canvas, qtbot, sink=sink)
    bed = rig.bed()
    rig.controller.set_active(True)
    rig.settle()
    sink.fail_on, sink.failures_left = fail_on, failures
    with caplog.at_level(logging.DEBUG, logger=LOGGER):
        rig.commands.execute(MoveItemsCommand([bed], QPointF(50.0, 0.0)))
        rig.settle()
    lines, debug = _own_records(caplog)
    assert [line.split(" (RuntimeError: ")[0] for line in lines] == [
        f"3D sync: {what}" for what in expected]
    assert all(line.endswith("FORGED LINE and more)") for line in lines)
    assert len(debug) == len(expected) and all(record.exc_info for record in debug)


def test_a_ground_stage_or_a_location_that_quotes_the_plan_is_one_log_line(
        canvas: CanvasView, qtbot, caplog: pytest.LogCaptureFixture) -> None:
    def broken(*_arguments: Any) -> GroundSpec:
        raise RuntimeError("tile of 'x'" + FORGED)

    rig = Rig(canvas, qtbot,
              location={"latitude": "52" + FORGED + "x" * 100_000, "longitude": 13.4})
    rig.controller.set_ground_stage(broken)
    with caplog.at_level(logging.DEBUG, logger=LOGGER):
        rig.controller.set_active(True)
        rig.settle()
    lines, _debug = _own_records(caplog)
    assert len(lines) == 2
    assert any(line.startswith("3D sync: no sun for location {'latitude': '52")
               for line in lines)
    assert max(map(len, lines)) < 500, "a value of any size is one capped line"
    assert any(line.startswith("3D sync: the ground stage failed") for line in lines)
    assert rig.recorder.sun == NO_LOCATION_SUN


def test_a_failing_build_adds_no_record_of_this_storys_own(
        canvas: CanvasView, qtbot, caplog: pytest.LogCaptureFixture) -> None:
    """A builder that fails is contained and logged by the scene contract
    (``core/scene3d/sync.py``), not here: this story's modules add nothing to the log
    for it — the user is told through the problems list, whose texts are made
    harmless on the way (``test_view3d_workspace_widget.py``)."""
    registry = production_registry()

    def broken(record: Record) -> tuple:
        raise ValueError(f"cannot build {record.name}{FORGED}")

    registry.register("RAISED_BED", broken, replace=True)
    rig = Rig(canvas, qtbot, registry=registry)
    bed = rig.bed()
    bed.name = "North bed" + FORGED
    with caplog.at_level(logging.DEBUG):
        rig.controller.set_active(True)
        rig.settle()
    assert rig.controller.problem_count == 1
    ours = [record for record in caplog.records
            if record.name.startswith("open_garden_planner.ui.view3d.")
            and not record.name.endswith(".snapshot")]
    assert ours == []


def test_shutdown_stops_everything(rig: Rig) -> None:
    bed = rig.bed()
    rig.controller.set_active(True)
    rig.settle()
    rig.controller.shutdown()
    rig.commands.execute(MoveItemsCommand([bed], QPointF(50.0, 0.0)))
    rig.clock.set_date(date(2027, 3, 3))
    assert rig.settle() == []
    assert rig.controller.active is False


# ── what a pass retired in the engine ────────────────────────────────────────


def test_a_pass_says_how_many_items_lost_their_models(rig: Rig) -> None:
    """``TickReport.retired``: the items whose engine Models this pass destroyed — a
    removed item and one whose geometry was replaced. Qt keeps graphics state for
    every Model it once drew until it is told to let go (ADR-060); the workspace
    counts these to know when."""
    bed = rig.bed()
    other = rig.bed(1200.0, 900.0)
    rig.controller.set_active(True)
    rig.settle()
    assert rig.reports[-1].retired == 0, "a first pass only adds"

    rig.commands.execute(MoveItemsCommand([bed], QPointF(40.0, 0.0)))
    rig.settle()
    assert rig.reports[-1].retired == 0, "a move keeps the Model"
    rig.commands.execute(recolour_fill(bed, QColor(10, 200, 30)))
    rig.settle()
    assert rig.reports[-1].retired == 0, "a recolour keeps the Model"

    old, new = build_rect_resize(bed, 500.0, 120.0, keep_center=True)
    rig.commands.execute(ResizeItemCommand(bed, old, new, apply_rect_like_geometry))
    rig.settle()
    assert rig.reports[-1].retired == 0, (
        "a resize keeps every part's Model (its reuse key is unchanged, #531); the old "
        "per-pass estimate said 1 here while production said 0 (#1014)")

    rig.commands.execute(DeleteItemsCommand(rig.scene, [bed, other]))
    rig.settle()
    assert rig.reports[-1].retired == 2

    rig.clock.set_time_of_day(time(9, 0))
    rig.settle()
    assert rig.reports[-1].snapshot is False and rig.reports[-1].retired == 0


def test_a_reset_and_a_recovery_count_everything_they_destroyed(canvas: CanvasView, qtbot) -> None:
    sink = FailingSink()
    rig = Rig(canvas, qtbot, sink=sink)
    bed = rig.bed()
    rig.bed(1200.0, 900.0)
    rig.bed(2200.0, 900.0)
    rig.controller.set_active(True)
    rig.settle()

    rig.controller.reset()                 # the whole engine scene goes: three items
    rig.settle()
    assert rig.reports[-1].retired == 3

    sink.fail_on, sink.failures_left = "update_transform", 1
    rig.commands.execute(MoveItemsCommand([bed], QPointF(50.0, 0.0)))
    rig.settle()
    assert rig.reports[-1].recovered is True
    assert rig.reports[-1].retired == 3, "the recovery cleared the sink: every Model was destroyed"

    rig.commands.execute(MoveItemsCommand([bed], QPointF(5.0, 0.0)))
    rig.settle()
    assert rig.reports[-1].retired == 0, "counted once"


def test_what_3d_remembers_of_a_plan_goes_with_the_plan_and_with_the_view(
        rig: Rig, monkeypatch: pytest.MonkeyPatch) -> None:
    """The plant builder's shape cache and the record layer's outline memories are per
    plan: dropped on a document change AND when the 3D view closes — a closed view
    must not keep a plan's worth of memory alive."""
    cleared: list[str] = []
    monkeypatch.setattr(plants, "clear_shape_cache", lambda: cleared.append("shapes"))
    monkeypatch.setattr(snapshot_module, "clear_outline_cache", lambda: cleared.append("outlines"))
    bed = rig.bed()
    rig.controller.set_active(True)
    rig.settle()
    rig.commands.execute(MoveItemsCommand([bed], QPointF(5.0, 0.0)))
    rig.clock.set_date(date(2026, 9, 9))
    rig.settle()
    assert cleared == [], "an edit session and a date change drop nothing"
    rig.controller.document_changed()
    assert cleared == ["shapes", "outlines"]
    rig.settle()
    rig.controller.shutdown()
    assert cleared == ["shapes", "outlines"] * 2


def _outlines_held() -> int:
    """How many outlines the record layer remembers right now — every ring-keyed memory
    there is (the contract story's own instrument, ``cache_info().entries``)."""
    return sum(memory.cache_info().entries for memory in polygon_module._memories)


def _hedge(rig: Rig, east: float, width: float = 300.0) -> PolygonItem:
    """A drawn hedge. Outlines are remembered by SHAPE: another width, another entry."""
    item = PolygonItem(
        [QPointF(east, 200.0), QPointF(east + width, 220.0), QPointF(east + width + 20.0, 520.0),
         QPointF(east + 40.0, 560.0)],
        object_type=ObjectType.HEDGE_POLYGON, layer_id=rig.scene.active_layer.id)
    rig.commands.execute(CreateItemCommand(rig.scene, item, "hedge"))
    return item


def test_the_old_plans_outlines_are_gone_with_the_plan_and_with_the_view(rig: Rig) -> None:
    """The real memories, not a stand-in. What a snapshot asks for stays remembered
    while snapshots go on — a plan that is gone would stay until two more snapshots
    had run, and with the view closed none does (about 30 MB for a large plan,
    measured by the contract story). After a document change the old plan's entries
    are gone AT ONCE, and the new plan's first snapshot is a first tick."""
    snapshot_module.clear_outline_cache()
    for index in range(3):
        _hedge(rig, 300.0 + 600.0 * index, 300.0 + 45.0 * index)
    rig.controller.set_active(True)
    rig.settle()
    three = _outlines_held()
    assert three >= 3, "three drawn outlines of three shapes are remembered"
    snapshots = rig.controller.snapshot_count

    rig.scene.clear()                      # a new plan …
    rig.controller.document_changed()
    assert _outlines_held() == 0, "… and not one outline of the old one is kept"
    _hedge(rig, 900.0, 512.0)
    rig.settle()
    assert rig.controller.snapshot_count == snapshots + 1
    one = _outlines_held()
    assert one * 3 == three, "the first snapshot of the new plan judged and cut ITS outline afresh"

    rig.controller.shutdown()              # the 3D view closes
    assert _outlines_held() == 0


# ── SEASON PLAYBACK (#531): a held date does not re-bake the lawns at its own rate ──


class _SeasonRig:
    """A lawn, a controller whose monotonic clock the test moves, and the two timers that
    book a trailing pass kept from firing (the test fires their passes by hand)."""

    def __init__(self, canvas: CanvasView, qtbot, monkeypatch: pytest.MonkeyPatch,
                 *, lawn: bool = True) -> None:
        self.now = [10.0]
        monkeypatch.setattr(sync_controller, "time", SimpleNamespace(
            monotonic=lambda: self.now[0], perf_counter=sync_controller.time.perf_counter))
        self.rig = Rig(canvas, qtbot, location=dict(BERLIN))
        layer = self.rig.scene.active_layer.id
        item = RectangleItem(0.0, 0.0, 2000.0, 1500.0,
                             object_type=ObjectType.LAWN if lawn else ObjectType.RAISED_BED,
                             layer_id=layer)
        self.rig.commands.execute(CreateItemCommand(self.rig.scene, item, "lawn"))
        self.lawn_id = str(item.item_id)
        self.canvas = canvas
        self.booked: list[int] = []
        controller = self.rig.controller
        for timer in (controller._date_timer, controller._season_timer):
            start = timer.start

            def book(interval_ms: int, start=start, timer=timer) -> None:
                if timer is controller._season_timer:
                    self.booked.append(interval_ms)
                start(2_147_483_647)  # never delivered: the test fires the pass itself

            monkeypatch.setattr(timer, "start", book)
        controller.set_active(True)
        _until_idle(self.rig)

    def fill(self) -> tuple[int, ...]:
        return tuple(self.rig.controller.sync.records[self.lawn_id].material.fill_rgba)

    def wanted(self, day: date) -> tuple[int, ...]:
        """The lawn's fill on ``day`` - what a from-scratch read of the scene gives."""
        records = snapshot_records(self.canvas.scene(), day, latitude_deg=BERLIN["latitude"])
        return tuple(records[self.lawn_id].material.fill_rgba)

    def pass_now(self) -> None:
        """One pass, now: wait for its report - not for ``idle``, which a held lawn's booked
        (here never delivered) trailing timer keeps false."""
        controller = self.rig.controller
        controller._date_timer.stop()
        controller._season_timer.stop()
        before = len(self.rig.reports)
        controller.mark_dirty()
        self.rig.qtbot.waitUntil(lambda: len(self.rig.reports) > before, timeout=5000)
        self.rig.qtbot.waitUntil(lambda: not controller.capturing, timeout=5000)


SUMMER, AUTUMN, LATE_AUTUMN = date(2027, 7, 1), date(2027, 9, 28), date(2027, 11, 12)


def test_a_single_date_pick_re_colours_the_lawns_at_once(
        canvas: CanvasView, qtbot, monkeypatch: pytest.MonkeyPatch) -> None:
    rig = _SeasonRig(canvas, qtbot, monkeypatch)
    assert len({rig.wanted(SUMMER), rig.wanted(AUTUMN), rig.wanted(LATE_AUTUMN)}) == 3
    rig.rig.clock.set_date(SUMMER)
    rig.pass_now()
    assert rig.fill() == rig.wanted(SUMMER)
    rig.now[0] += 5.0                                    # a pick, not a held key
    rig.rig.clock.set_date(AUTUMN)
    rig.pass_now()
    assert rig.fill() == rig.wanted(AUTUMN)
    assert rig.rig.controller.season_deferrals == 0
    assert rig.rig.controller.season_date == AUTUMN


def test_a_held_date_keeps_the_lawns_colour_until_it_rests(
        canvas: CanvasView, qtbot, monkeypatch: pytest.MonkeyPatch) -> None:
    """A re-coloured lawn is a re-bake of every tile under it, and each tile Model Qt Quick
    3D destroys keeps memory (#531/#532): a held arrow key grew the process by 60 MB a
    minute. While the date keeps changing the lawns show the date they showed; the pass
    after it rests shows the plan date's - and the meadow's tint follows the SAME date."""
    rig = _SeasonRig(canvas, qtbot, monkeypatch)
    controller = rig.rig.controller
    rig.rig.clock.set_date(SUMMER)
    rig.pass_now()
    rig.now[0] += 5.0
    rig.rig.clock.set_date(AUTUMN)                       # the first step of a held key
    rig.pass_now()
    rig.now[0] += 0.1
    rig.rig.clock.set_date(LATE_AUTUMN)                  # the key repeats
    rig.now[0] += 0.5
    rig.pass_now()                                       # the throttled regrowth of that step
    assert controller.pass_date == LATE_AUTUMN, "the plants and the light follow the date"
    assert rig.fill() == rig.wanted(AUTUMN), "the lawns keep the colour they showed"
    assert controller.season_date == AUTUMN
    assert controller.season_deferrals == 1
    assert rig.booked and rig.booked[-1] <= sync_controller.SEASON_REST_MS, "the end of the hold is booked"
    assert not controller.idle, "a lawn held back from the plan date is work on its way"
    rig.now[0] += 1.0                                    # the key is let go
    rig.pass_now()
    assert rig.fill() == rig.wanted(LATE_AUTUMN)
    assert controller.season_date == LATE_AUTUMN
    assert controller.season_deferrals == 1
    assert controller.idle


def test_a_recording_never_holds_the_lawns_colour(
        canvas: CanvasView, qtbot, monkeypatch: pytest.MonkeyPatch) -> None:
    """A tour's date steps come under ``SEASON_REST_MS`` apart, and every frame of a video
    must show the plan date's lawns (review round 5: 57 stale steps of 60)."""
    rig = _SeasonRig(canvas, qtbot, monkeypatch)
    controller = rig.rig.controller
    assert controller.hold_season is True
    controller.hold_season = False
    rig.rig.clock.set_date(SUMMER)
    rig.pass_now()
    day = SUMMER
    for _ in range(12):
        rig.now[0] += 0.3
        day += timedelta(days=11)
        rig.rig.clock.set_date(day)
        rig.pass_now()
        assert rig.fill() == rig.wanted(day), day
        assert controller.season_date == day
    assert controller.season_deferrals == 0


def test_a_date_that_never_rests_still_re_colours_the_lawns_once_in_a_while(
        canvas: CanvasView, qtbot, monkeypatch: pytest.MonkeyPatch) -> None:
    rig = _SeasonRig(canvas, qtbot, monkeypatch)
    controller = rig.rig.controller
    rig.rig.clock.set_date(SUMMER)
    rig.pass_now()
    rig.now[0] += 5.0
    rig.rig.clock.set_date(AUTUMN)
    rig.pass_now()
    shown_at = rig.now[0]
    day = AUTUMN
    while rig.now[0] - shown_at < sync_controller.SEASON_MAX_HOLD_MS / 1000.0 - 0.5:
        rig.now[0] += 0.4                                # a key that never lets go
        day += timedelta(days=3)
        rig.rig.clock.set_date(day)
    rig.pass_now()
    assert rig.fill() == rig.wanted(AUTUMN), "still held, a moment before the longest hold"
    while rig.now[0] - shown_at < sync_controller.SEASON_MAX_HOLD_MS / 1000.0 + 0.1:
        rig.now[0] += 0.4
        day += timedelta(days=3)
        rig.rig.clock.set_date(day)
    rig.pass_now()
    assert rig.fill() == rig.wanted(day), "after the longest hold the lawns take the date"
    assert controller.season_date == day


def test_a_plan_without_a_lawn_holds_nothing(
        canvas: CanvasView, qtbot, monkeypatch: pytest.MonkeyPatch) -> None:
    """Nothing to hold: no trailing pass is booked, ``idle`` does not wait for one, and the
    meadow's date is the plan date's even while the date keeps changing."""
    rig = _SeasonRig(canvas, qtbot, monkeypatch, lawn=False)
    controller = rig.rig.controller
    rig.rig.clock.set_date(SUMMER)
    rig.pass_now()
    rig.now[0] += 5.0
    rig.rig.clock.set_date(AUTUMN)
    rig.pass_now()
    rig.now[0] += 0.1
    rig.rig.clock.set_date(LATE_AUTUMN)
    rig.now[0] += 0.5
    rig.pass_now()
    assert controller.pass_date == LATE_AUTUMN and controller.season_date == LATE_AUTUMN
    assert controller.season_deferrals == 0 and not controller._season_timer.isActive()


def test_a_new_plan_shows_its_own_dates_lawns(
        canvas: CanvasView, qtbot, monkeypatch: pytest.MonkeyPatch) -> None:
    rig = _SeasonRig(canvas, qtbot, monkeypatch)
    controller = rig.rig.controller
    rig.rig.clock.set_date(SUMMER)
    rig.pass_now()
    assert controller._season_date == SUMMER
    controller._drop_plan_memories()                     # a document change
    assert controller._season_date is None, "a new plan forgets the held date"


# ── L4: a drag over a lawn re-cuts its blades at most once per interval (#388) ──


def _lawn_and_terrace(rig: Rig) -> tuple[Any, Any]:
    layer = rig.scene.active_layer.id
    lawn = RectangleItem(0.0, 0.0, 2000.0, 1500.0, object_type=ObjectType.LAWN, layer_id=layer)
    rig.commands.execute(CreateItemCommand(rig.scene, lawn, "lawn"))
    terrace = RectangleItem(400.0, 400.0, 300.0, 200.0, object_type=ObjectType.TERRACE_PATIO,
                            layer_id=layer)
    rig.commands.execute(CreateItemCommand(rig.scene, terrace, "terrace"))
    return lawn, terrace


def _rebuilds(rig: Rig, item_id: str) -> int:
    return sum(1 for report in rig.reports if item_id in report.changes.geometry)


@pytest.mark.parametrize("dragged", ["terrace", "lawn"])
def test_a_drag_over_a_lawn_re_cuts_its_blades_at_most_once_per_interval(
        canvas: CanvasView, qtbot, monkeypatch: pytest.MonkeyPatch, dragged: str) -> None:
    """Senior review of #388, P1: a lawn's cut-outs are the other items' outlines in
    the lawn's own frame, so every drag step of a flat item over it — and of the lawn
    itself — changed them, and the sink destroyed and rebuilt the lawn's blade Model
    (up to 36,000 blades, and about 15-20 kB Qt Quick 3D keeps of every destroyed
    Model, #531) at the pointer's rate: 12 rebuilds in 12 steps. A change of the
    CONTEXT params alone is now applied at most once per ``CONTEXT_REBUILD_MIN_MS``:
    the first at once, the last when the interval is over; the item's own move is
    never held back. The controller's clock is a fake one, so that how fast this
    machine runs the steps decides nothing."""
    now = [1000.0]
    monkeypatch.setattr(sync_controller, "time", SimpleNamespace(
        monotonic=lambda: now[0], perf_counter=time_module.perf_counter))
    rig = Rig(canvas, qtbot)
    lawn, terrace = _lawn_and_terrace(rig)
    rig.controller.set_active(True)
    rig.settle()
    lawn_id, moved = str(lawn.item_id), (terrace if dragged == "terrace" else lawn)
    rig.reports.clear()
    steps = 12
    for _step in range(steps):   # a drag: a step a turn, all inside one interval
        moved.setPos(moved.pos() + QPointF(15.0, 5.0))
        rig.settle()
    assert _rebuilds(rig, lawn_id) == 1, "the first step at once, the rest held back"
    assert rig.controller.context_deferrals >= steps - 1   # a pass a step at least
    if dragged == "lawn":   # its own move is in 3D at every step
        moves = sum(1 for report in rig.reports if lawn_id in report.changes.transform)
        assert moves == steps
    assert _held(rig) == [lawn_id]
    _trailing_pass(rig, now)
    assert _rebuilds(rig, lawn_id) == 2, "the trailing pass"
    applied = rig.controller.sync.records[lawn_id].params["lawn_cutouts"]
    assert applied == snapshot_records(rig.scene, rig.clock.plan_date)[lawn_id].params["lawn_cutouts"]
    rig.assert_equals_a_from_scratch_apply()


def test_an_item_wiggled_across_a_lawn_s_box_edge_is_still_held(
        canvas: CanvasView, qtbot, monkeypatch: pytest.MonkeyPatch) -> None:
    """Round 6 of the senior review, P1: a lawn's cut-outs param is there only while
    another item's box meets the lawn's, so it comes and goes as a terrace crosses the
    edge. A rule that held only records whose context kept the same params let every
    such step through: 12 blade rebuilds in 12 steps. Only a record that becomes or
    stops being a lawn is not held."""
    now = _fake_clock(monkeypatch)
    rig = Rig(canvas, qtbot)
    layer = rig.scene.active_layer.id
    lawn = RectangleItem(0.0, 0.0, 2000.0, 1500.0, object_type=ObjectType.LAWN, layer_id=layer)
    rig.commands.execute(CreateItemCommand(rig.scene, lawn, "lawn"))
    terrace = RectangleItem(2005.0, 400.0, 300.0, 200.0, object_type=ObjectType.TERRACE_PATIO,
                            layer_id=layer)
    rig.commands.execute(CreateItemCommand(rig.scene, terrace, "terrace"))
    rig.controller.set_active(True)
    rig.settle()
    lawn_id = str(lawn.item_id)
    rig.reports.clear()
    steps = 12
    for step in range(steps):   # across the lawn box's east edge and back, one interval
        terrace.setPos(terrace.pos() + QPointF(-10.0 if step % 2 == 0 else 10.0, 3.0))
        rig.settle()
    assert _rebuilds(rig, lawn_id) <= 1, "the first step at once, the rest held back"
    assert rig.controller.context_deferrals >= steps - 2
    assert _held(rig) == [lawn_id]   # the sliver of the first step
    _trailing_pass(rig, now)   # the terrace is outside the box again: the sliver goes
    rig.assert_equals_a_from_scratch_apply()


def _fake_clock(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    now = [1000.0]
    monkeypatch.setattr(sync_controller, "time", SimpleNamespace(
        monotonic=lambda: now[0], perf_counter=time_module.perf_counter))
    return now


def test_a_house_retyped_as_a_greenhouse_inside_a_hold_drops_its_door_wall(
        canvas: CanvasView, qtbot, monkeypatch: pytest.MonkeyPatch) -> None:
    """#611: only context parameters BOTH kinds consume can survive a hold."""
    now = _fake_clock(monkeypatch)
    rig = Rig(canvas, qtbot)
    house = RectangleItem(500.0, 500.0, 400.0, 300.0, object_type=ObjectType.HOUSE,
                          layer_id=rig.scene.active_layer.id)
    rig.commands.execute(CreateItemCommand(rig.scene, house, "house"))
    rig.controller.set_active(True)
    rig.settle()
    item_id = str(house.item_id)
    before = rig.controller.sync.records[item_id]
    with_door = Record(before.item_id, before.kind, before.shape, before.footprints,
                       before.transform, before.material, height_cm=before.height_cm,
                       params=before.params.merged({"door_wall": 0}))
    rig.controller.sync.apply({item_id: with_door})
    rig.controller._context_at = now[0]  # noqa: SLF001 - deterministic active hold
    house.object_type = ObjectType.GREENHOUSE
    rig.controller.mark_dirty()
    rig.settle()
    assert "door_wall" not in rig.controller.sync.records[item_id].params
    rebuilt = _rebuilds(rig, item_id)
    _trailing_pass(rig, now)
    assert _rebuilds(rig, item_id) == rebuilt, "no redundant trailing greenhouse rebuild"


def test_lawn_blades_follow_the_active_preset_without_a_delayed_context_rebuild(
        canvas: CanvasView, qtbot, monkeypatch: pytest.MonkeyPatch) -> None:
    """#607: Low removes geometry; High rebuilds from the current lawn and cutouts."""
    from open_garden_planner.core.scene3d.builders.surfaces import sward_cache_info

    _fake_clock(monkeypatch)
    rig = Rig(canvas, qtbot, registry=production_registry())
    lawn = _lawn(rig, 0.0)
    rig.controller.set_lawn_blades(False)
    before = sward_cache_info()["misses"]
    rig.controller.set_active(True)
    rig.settle()
    item_id = str(lawn.item_id)
    assert not rig.sink.state().items[item_id].parts
    assert sward_cache_info()["misses"] == before
    rig.controller.set_lawn_blades(True)
    rig.settle()
    assert rig.sink.state().items[item_id].parts
    assert rig.controller.sync.records[item_id].params["lawn_blades"] > 0
    rig.controller.set_lawn_blades(False)
    rig.settle()
    assert not rig.sink.state().items[item_id].parts


def _held(rig: Rig) -> list[str]:
    """The records whose applied context params are not the plan's: what a hold keeps
    back. The timer cannot say it: the real one may have fired already on a slow runner
    — its pass, still inside the fake clock's interval, only books it again (CI once
    read it between the two) — but the held params outlive that pass."""
    def context(record: Record) -> dict[str, object]:
        return {key: value for key, value in record.params.items() if key in CONTEXT_PARAMS}

    applied = rig.controller.sync.records
    return [item_id for item_id, record in snapshot_records(rig.scene, rig.clock.plan_date).items()
            if item_id in applied and context(applied[item_id]) != context(record)]


def _trailing_pass(rig: Rig, now: list[float]) -> None:
    """The interval is over (the fake clock) and the booked trailing pass runs: the
    timer's own signal, not a real wait a busy worker could outlast."""
    timer = rig.controller._context_timer   # noqa: SLF001
    now[0] += sync_controller.CONTEXT_REBUILD_MIN_MS / 1000.0 + 0.01
    timer.stop()
    timer.timeout.emit()
    rig.settle()
    assert _held(rig) == [], "the trailing pass applies the plan"


def _set_height(rig: Rig, item: Any, height_cm: float) -> None:
    """The Properties panel's own height edit (0 = automatic): one command, after which
    the scene restacks the ground band (PF-CAN-22). A bare metadata write skips that
    restack and leaves the 2D paint order — which a lawn's cut-outs follow — in a state
    no user can reach. One panel per rig: each panel connects to the scene's history
    signals."""
    if rig.height_panel is None:
        rig.height_panel = PropertiesPanel(command_manager=rig.commands)
        rig.qtbot.addWidget(rig.height_panel)
    rig.height_panel._on_object_height_changed(item, height_cm)   # noqa: SLF001
    assert explicit_height_cm(item.metadata) == (height_cm or None), "the edit was a no-op"


def _lawn(rig: Rig, x: float) -> Any:
    lawn = RectangleItem(x, 0.0, 3000.0, 3000.0, object_type=ObjectType.LAWN,
                         layer_id=rig.scene.active_layer.id)
    rig.commands.execute(CreateItemCommand(rig.scene, lawn, "lawn"))
    return lawn


def test_a_held_blade_share_never_breaks_the_plans_blade_budget(
        canvas: CanvasView, qtbot, monkeypatch: pytest.MonkeyPatch) -> None:
    """Senior review of #388, round 2, P1: the blade share is a context param, so a held
    lawn kept its old, larger share while new lawns got theirs — 80,000 blades in the
    scene against a plan budget of 60,000. A held pass keeps the budget."""
    from open_garden_planner.core.scene3d.context import MAX_PLAN_BLADES

    _fake_clock(monkeypatch)
    rig = Rig(canvas, qtbot)
    _lawn(rig, 0.0)
    rig.controller.set_active(True)
    rig.settle()
    _lawn(rig, 4000.0)       # two more lawns inside one interval: the first lawn's
    rig.settle()             # cut-outs are not touched, its share is
    _lawn(rig, 8000.0)
    rig.settle()
    applied = [record.params["lawn_blades"] for record in rig.controller.sync.records.values()
               if record.kind == "LAWN"]
    assert len(applied) == 3 and sum(applied) <= MAX_PLAN_BLADES, applied


def _applied_shares(rig: Rig) -> list[object]:
    return [record.params.get("lawn_blades") for record in rig.controller.sync.records.values()
            if record.kind == "LAWN"]


def test_an_item_that_becomes_a_lawn_inside_a_hold_keeps_the_blade_budget(
        canvas: CanvasView, qtbot, monkeypatch: pytest.MonkeyPatch) -> None:
    """Round 3 of the senior review, P1: a held share that is MISSING kept no share at
    all — a terrace turned into a lawn inside the interval was built with its own
    count, up to 36,000 blades: 75,637 in the scene against 60,000. A record whose kind
    changed is not held now, and the other lawns' held shares give way to the budget."""
    from open_garden_planner.core.scene3d.context import MAX_PLAN_BLADES

    _fake_clock(monkeypatch)
    rig = Rig(canvas, qtbot)
    _lawn(rig, 0.0)
    _lawn(rig, 4000.0)
    terrace = RectangleItem(4500.0, 500.0, 1000.0, 1000.0, object_type=ObjectType.TERRACE_PATIO,
                            layer_id=rig.scene.active_layer.id)
    rig.commands.execute(CreateItemCommand(rig.scene, terrace, "terrace"))
    rig.controller.set_active(True)
    rig.settle()
    terrace.setPos(terrace.pos() + QPointF(40.0, 0.0))   # a cut-out moves: applied at once,
    rig.settle()                                         # and the interval begins
    deferred = rig.controller.context_deferrals

    def retype(item: Any, kind: ObjectType) -> None:
        item.object_type = kind
        item.update()

    rig.commands.execute(ChangePropertyCommand(
        terrace, "type", ObjectType.TERRACE_PATIO, ObjectType.LAWN, retype))
    rig.settle()
    assert rig.controller.context_deferrals == deferred + 1, "the pass was a held one"
    shares = _applied_shares(rig)
    assert len(shares) == 3 and all(isinstance(share, int) for share in shares), shares
    assert sum(shares) <= MAX_PLAN_BLADES, shares


@pytest.mark.parametrize("change", ["a terrace", "a height"])
def test_a_lawn_that_stops_being_one_inside_a_hold_keeps_no_lawn_params(
        canvas: CanvasView, qtbot, monkeypatch: pytest.MonkeyPatch, change: str) -> None:
    """Rounds 4 and 5 of the senior review: a held record took the context params of the
    record the sink held — a lawn turned into a terrace, or given a height (a plain
    prism), inside the interval carried its blade share and cut-outs on, and the
    trailing pass rebuilt it once more. A record that stops (or starts) being a lawn is
    applied as it is."""
    _fake_clock(monkeypatch)
    rig = Rig(canvas, qtbot)
    _lawn(rig, 0.0)
    turned = _lawn(rig, 4000.0)
    terrace = RectangleItem(500.0, 500.0, 300.0, 200.0, object_type=ObjectType.TERRACE_PATIO,
                            layer_id=rig.scene.active_layer.id)
    rig.commands.execute(CreateItemCommand(rig.scene, terrace, "terrace"))
    rig.controller.set_active(True)
    rig.settle()
    terrace.setPos(terrace.pos() + QPointF(40.0, 0.0))   # applied at once: the interval begins
    rig.settle()
    deferred = rig.controller.context_deferrals

    if change == "a terrace":
        def retype(item: Any, kind: ObjectType) -> None:
            item.object_type = kind
            item.update()

        rig.commands.execute(ChangePropertyCommand(
            turned, "type", ObjectType.LAWN, ObjectType.TERRACE_PATIO, retype))
    else:
        _set_height(rig, turned, 50.0)
    rig.settle()
    assert rig.controller.context_deferrals == deferred + 1, "the other lawn's share was held"
    applied = rig.controller.sync.records[str(turned.item_id)]
    assert "lawn_blades" not in applied.params and "lawn_cutouts" not in applied.params


def test_a_held_lawn_without_a_share_never_fits_the_blade_budget() -> None:
    """The budget check's guard: were a lawn ever held with params that carry no share,
    its builder would take the lawn's own count — the check says it does not fit."""
    lawn = Record("lawn", "LAWN", "polygon", (((0.0, 0.0), (100.0, 0.0), (100.0, 100.0)),),
                  Transform(), Material("LAWN", (90, 160, 70, 255)), params=Params({"lawn_blades": 100}))
    assert sync_controller._fits_the_blade_budget({"lawn": lawn}, {})   # noqa: SLF001
    assert not sync_controller._fits_the_blade_budget({"lawn": lawn}, {"lawn": {}})   # noqa: SLF001
    assert not sync_controller._fits_the_blade_budget(   # noqa: SLF001
        {"lawn": lawn}, {"lawn": {"lawn_blades": sync_controller.MAX_PLAN_BLADES + 1}})


def test_a_lawn_resized_inside_a_hold_leaves_the_other_lawns_alone(
        canvas: CanvasView, qtbot, monkeypatch: pytest.MonkeyPatch) -> None:
    """Round 3 of the senior review, P2: a held share was cut to its new one whenever
    that was smaller, so a lawn grown step by step next to another (the budget binds:
    two lawns want 72,000) rebuilt the OTHER lawn — up to 36,000 blades and a destroyed
    Model (#531) — in 12 of 12 steps. The old shares are kept while their total fits."""
    from open_garden_planner.core.scene3d.context import MAX_PLAN_BLADES

    now = _fake_clock(monkeypatch)
    rig = Rig(canvas, qtbot)
    grown, other = _lawn(rig, 0.0), _lawn(rig, 4000.0)
    rig.controller.set_active(True)
    rig.settle()
    # The geometry lane can outlive settle's fixed wait under a loaded full
    # suite; the FIRST pass must land before its budget is asserted.
    qtbot.waitUntil(lambda: rig.controller.apply_count >= 1, timeout=5000)
    assert sum(_applied_shares(rig)) == MAX_PLAN_BLADES   # the budget binds
    other_id = str(other.item_id)
    rig.reports.clear()

    steps = 12
    for _step in range(steps):   # a drag of the resize handle: 50 cm a step
        old, new = build_rect_resize(grown, grown.rect().width() + 50.0, grown.rect().height(),
                                     keep_center=False)
        rig.commands.execute(ResizeItemCommand(grown, old, new, apply_rect_like_geometry))
        rig.settle()
    qtbot.waitUntil(lambda: other_id in _held(rig), timeout=5000)
    assert _rebuilds(rig, other_id) <= 1, "the first step at once, then left alone"
    assert sum(_applied_shares(rig)) <= MAX_PLAN_BLADES
    _trailing_pass(rig, now)
    rig.assert_equals_a_from_scratch_apply()


def test_holdable_context_never_holds_a_gained_key_or_a_mask_while_the_solid_changes() -> None:
    """4th review of #1046: a record that gains a context key has nothing old to hold,
    and a held mask would let blades through a covering that became relevant when the
    lawn's own height changed. Both apply at once; a mask change on the same solid is
    still held."""
    import dataclasses

    from open_garden_planner.core.scene3d.record import PARAM_LAWN_CUTOUTS
    from open_garden_planner.ui.view3d.sync_controller import holdable_context
    from tests.unit.scene3d_builder_cases import polygon_record, rectangle

    mask_a = ((0.0, 0.0), (10.0, 0.0), (10.0, 10.0))
    mask_b = ((0.0, 0.0), (20.0, 0.0), (20.0, 20.0))
    flat = polygon_record("LAWN", rectangle(400.0, 400.0), None)
    raised = dataclasses.replace(flat, height_cm=2.0)
    raised_a = dataclasses.replace(raised, params=raised.params.merged({PARAM_LAWN_CUTOUTS: mask_a}))
    raised_b = dataclasses.replace(raised, params=raised.params.merged({PARAM_LAWN_CUTOUTS: mask_b}))
    flat_a = dataclasses.replace(flat, params=flat.params.merged({PARAM_LAWN_CUTOUTS: mask_a}))
    assert PARAM_LAWN_CUTOUTS in holdable_context(raised_a, raised_b)
    assert PARAM_LAWN_CUTOUTS not in holdable_context(raised_a, flat_a)
    assert PARAM_LAWN_CUTOUTS not in holdable_context(flat, raised_a)
    # a key that appears or disappears on the same solid is still held (the edge wiggle)
    assert PARAM_LAWN_CUTOUTS in holdable_context(flat, flat_a)
    assert PARAM_LAWN_CUTOUTS in holdable_context(flat_a, flat)


def test_a_raised_lawn_lowered_inside_a_hold_keeps_the_blade_budget(
        canvas: CanvasView, qtbot, monkeypatch: pytest.MonkeyPatch) -> None:
    """A lawn with a height is a plain solid and takes no blade share. Lowered inside a
    held interval it gains its share and cut-outs at once (nothing old to hold), while
    the other lawn's share is held: its old 36,000 and the new lawn's 30,000 do not fit,
    so the held share gives way to its new one."""
    from open_garden_planner.core.scene3d.context import MAX_PLAN_BLADES

    now = _fake_clock(monkeypatch)
    rig = Rig(canvas, qtbot)
    _lawn(rig, 0.0)
    raised = _lawn(rig, 4000.0)
    _set_height(rig, raised, 50.0)
    terrace = RectangleItem(500.0, 500.0, 300.0, 200.0, object_type=ObjectType.TERRACE_PATIO,
                            layer_id=rig.scene.active_layer.id)
    rig.commands.execute(CreateItemCommand(rig.scene, terrace, "terrace"))
    on_raised = RectangleItem(4500.0, 500.0, 300.0, 200.0, object_type=ObjectType.TERRACE_PATIO,
                              layer_id=rig.scene.active_layer.id)
    rig.commands.execute(CreateItemCommand(rig.scene, on_raised, "terrace on the raised lawn"))
    rig.controller.set_active(True)
    rig.settle()
    assert sorted(_applied_shares(rig), key=str) == [36_000, None]   # the raised lawn takes none
    terrace.setPos(terrace.pos() + QPointF(40.0, 0.0))   # a cut-out moves: applied at once,
    rig.settle()                                         # and the interval begins
    deferred = rig.controller.context_deferrals
    _set_height(rig, raised, 0.0)   # lowered: into the ground band, under the terrace on it
    rig.settle()
    assert rig.controller.context_deferrals == deferred + 1, "the other lawn's share was held"
    lowered = rig.controller.sync.records[str(raised.item_id)].params
    assert "lawn_cutouts" in lowered, "no blades through the terrace on it, not even for an interval"
    shares = _applied_shares(rig)
    assert all(isinstance(share, int) for share in shares) and sum(shares) <= MAX_PLAN_BLADES, shares
    # nothing is left held: the budget check already gave the other lawn its new share
    # (it did not fit beside the lowered one), so the trailing pass has nothing to apply
    assert _held(rig) == []
    _trailing_pass(rig, now)
    rig.assert_equals_a_from_scratch_apply()


def test_a_recovery_inside_a_hold_applies_the_plan_unheld(
        canvas: CanvasView, qtbot, monkeypatch: pytest.MonkeyPatch) -> None:
    """Round 3 of the senior review: a pass whose apply fails is rebuilt from scratch,
    and that rebuild applies the snapshot as it is — nothing held back."""
    _fake_clock(monkeypatch)
    sink = FailingSink()
    rig = Rig(canvas, qtbot, sink=sink)
    lawn, terrace = _lawn_and_terrace(rig)
    rig.controller.set_active(True)
    rig.settle()
    lawn_id = str(lawn.item_id)
    terrace.setPos(terrace.pos() + QPointF(40.0, 0.0))   # applied at once
    rig.settle()
    sink.fail_on, sink.failures_left = "update_transform", 1
    terrace.setPos(terrace.pos() + QPointF(40.0, 0.0))   # held — and the pass fails
    rig.settle()
    assert rig.controller.recovery_count == 1 and rig.reports[-1].recovered is True
    truth = snapshot_records(rig.scene, rig.clock.plan_date)[lawn_id].params["lawn_cutouts"]
    assert rig.controller.sync.records[lawn_id].params["lawn_cutouts"] == truth


def test_a_document_change_and_a_pause_end_a_held_context(
        canvas: CanvasView, qtbot, monkeypatch: pytest.MonkeyPatch) -> None:
    """Round 2 of the senior review: the hold outlived a document change (whose first
    pass must be a plain apply of the new plan), and its timer outlived a pause and
    ``shutdown()``."""
    _fake_clock(monkeypatch)
    rig = Rig(canvas, qtbot)
    lawn, terrace = _lawn_and_terrace(rig)
    rig.controller.set_active(True)
    rig.settle()
    lawn_id = str(lawn.item_id)
    for _step in range(2):
        terrace.setPos(terrace.pos() + QPointF(40.0, 0.0))
        rig.settle()
    assert rig.controller._context_timer.isActive()   # noqa: SLF001 - a change is held
    assert not rig.controller.idle                     # … and the view is not at rest
    rig.controller.document_changed()
    assert not rig.controller._context_timer.isActive()   # noqa: SLF001
    rig.settle()
    truth = snapshot_records(rig.scene, rig.clock.plan_date)[lawn_id].params["lawn_cutouts"]
    assert rig.controller.sync.records[lawn_id].params["lawn_cutouts"] == truth

    terrace.setPos(terrace.pos() + QPointF(40.0, 0.0))   # held again …
    rig.settle()
    terrace.setPos(terrace.pos() + QPointF(40.0, 0.0))
    rig.settle()
    assert rig.controller._context_timer.isActive()   # noqa: SLF001
    rig.controller.set_active(False)                    # … and a pause stops its timer
    assert not rig.controller._context_timer.isActive()   # noqa: SLF001
    assert rig.controller.dirty, "the catch-up pass applies what was held"
    rig.controller.shutdown()
    assert not rig.controller._context_timer.isActive()   # noqa: SLF001
