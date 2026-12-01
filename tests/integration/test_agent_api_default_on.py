"""Default-on containment (US-D1.1).

The Agent API server defaults to ON in production, so the test harness must keep
it disabled and the app's auto-start path must honour that — otherwise a full-app
test that pumps the event loop past the 1500 ms deferred start would bind a real
loopback port and hang. These tests are the positive proof that containment
holds (they fail loudly if the autouse guard regresses).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from PyQt6.QtCore import QPointF

from open_garden_planner.app.application import GardenPlannerApp
from open_garden_planner.app.settings import get_settings
from open_garden_planner.ui.operations.resolve import item_center, resolve_item
from tests.operation_calls import call_op, op_context


@pytest.fixture(autouse=True)
def _no_welcome_dialog(_reset_app_settings: Any) -> None:
    """Suppress the deferred (singleShot 500 ms) modal Welcome dialog.

    These tests construct several GardenPlannerApp instances; if any lives long
    enough for the startup timer to fire while qtbot pumps events, the modal
    Welcome dialog blocks the run. Depends on the conftest reset so this write
    survives the per-test store clear.
    """
    get_settings().show_welcome_on_startup = False


def test_guard_keeps_agent_api_disabled_in_tests() -> None:
    # The autouse `_disable_agent_api_server` fixture must win over the new
    # default-ON, so no test ever binds 127.0.0.1:8765.
    assert get_settings().agent_api_enabled is False


def test_app_does_not_autostart_server_when_disabled(qtbot: Any) -> None:
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    # Invoke the deferred auto-start path directly (no 1500 ms wait). With the
    # guard keeping the setting off, it must NOT construct or bind a server.
    win._maybe_start_agent_api()
    try:
        assert win._agent_server is None
    finally:
        win._stop_agent_api()  # defensive no-op when None


class _StubAgentServer:
    """Minimal stand-in for AgentApiServer — no real socket bound."""

    def __init__(
        self,
        *,
        is_running: bool,
        url: str = "http://127.0.0.1:8765/mcp",
        write_token: str | None = None,
    ) -> None:
        self.is_running = is_running
        self.url = url
        # Mirrors AgentApiServer.write_token: the token the *running* server
        # validates, which the app hands to clients (not the settings value).
        self.write_token = write_token


def test_agent_api_running_url_is_none_without_a_server(qtbot: Any) -> None:
    """US-D1.6: both the Help menu and Preferences 'Connect…' entry points
    derive their URL from this one method — pin it directly, not just
    through the fake-parent-window stand-ins used in the dialog-level tests."""
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        assert win._agent_server is None
        assert win.agent_api_running_url() is None
    finally:
        win._stop_agent_api()


def test_agent_api_running_url_reflects_is_running(qtbot: Any) -> None:
    """The exact bug US-D1.6 round 3 fixed: a *constructed* server that
    isn't actually running (e.g. it failed to bind) must still yield None,
    not its (dead) URL — is_running is the only source of truth."""
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        win._agent_server = _StubAgentServer(is_running=False)
        assert win.agent_api_running_url() is None

        win._agent_server = _StubAgentServer(is_running=True, url="http://127.0.0.1:9191/mcp")
        assert win.agent_api_running_url() == "http://127.0.0.1:9191/mcp"
    finally:
        win._agent_server = None
        win._stop_agent_api()


# ---------------------------------------------------------------------------
# US-D2.0: the app's own write-provider bodies + write-token accessor.
# The end-to-end server test (test_agent_api_writes.py) reimplements the write
# logic against a bare view; these pin GardenPlannerApp's actual delegation
# (_do_agent_move_object/_do_agent_delete_object/_resolve_agent_item), run
# directly on the main thread (no server, no networking, deterministic).
# ---------------------------------------------------------------------------


def _add_tree(win: GardenPlannerApp) -> Any:
    from open_garden_planner.core.object_types import ObjectType
    from open_garden_planner.ui.canvas.items import CircleItem

    item = CircleItem(300, 300, 20, object_type=ObjectType.TREE)
    win.canvas_scene.addItem(item)
    return item


def _discard_on_close(monkeypatch: Any) -> None:
    """Mutating a plan dirties it; qtbot's teardown close would then block on the
    unsaved-changes modal. Auto-answer Discard (mirrors test_tasks.py)."""
    from PyQt6.QtWidgets import QMessageBox

    monkeypatch.setattr(
        QMessageBox, "question",
        lambda *_a, **_k: QMessageBox.StandardButton.Discard,
    )


# --- US-D2.1: create_object orchestration ---------------------------------
#
# These pin what create_object must mirror from the GUI's own gallery-drop path
# (CanvasView drop handler): species auto-populate, the US-E8 planting-date
# stamp, and active-layer assignment.
#
# Bed membership is NOT reconciled here: CreateItemCommand.execute already calls
# _auto_parent_plant (and undo calls _detach_from_parent), so the link is part of
# the single create step. That is the opposite of move_object, whose
# MoveItemsCommand has no such hook and must reconcile explicitly.


def test_do_agent_create_object_is_one_undoable_step(
    qtbot: Any, monkeypatch: Any
) -> None:
    from uuid import UUID

    _discard_on_close(monkeypatch)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        before = len(win.canvas_scene.items())

        result = call_op(
            win, "create_object",
            object_type="TREE",
            x=300.0,
            y=400.0,
            width=None,
            height=None,
            radius=None,
            name=None,
            species=None,
        )

        assert result["action"] == "create"
        assert result["bed_membership_changed"] is False
        item = win.canvas_scene.find_item_by_id(UUID(result["item_id"]))
        assert item is not None
        assert len(win.canvas_scene.items()) > before

        # Exactly ONE undo step removes it again (invariants #3/#4/#13).
        assert win.canvas_view.command_manager.can_undo
        win.canvas_view.command_manager.undo()
        assert win.canvas_scene.find_item_by_id(UUID(result["item_id"])) is None
        assert win.canvas_view.command_manager.can_undo is False
    finally:
        win._stop_agent_api()


def test_created_plant_gets_todays_planting_date(qtbot: Any, monkeypatch: Any) -> None:
    """US-E8: EVERY new plant is dated at creation, species or not -- the date
    drives the growth model, and therefore the shadow/heatmap/3D views. The GUI
    stamps it deliberately outside its species guard; so must this."""
    from datetime import date
    from typing import Any as _Any
    from uuid import UUID

    from open_garden_planner.core.growth_model import (
        planting_date_from_metadata,
        stamp_default_planting_date,
    )

    _discard_on_close(monkeypatch)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        # No species -- the stamp must still happen.
        result = call_op(
            win, "create_object",
            object_type="PERENNIAL",
            x=100.0,
            y=100.0,
            width=None,
            height=None,
            radius=None,
            name=None,
            species=None,
        )
        item = win.canvas_scene.find_item_by_id(UUID(result["item_id"]))
        assert item is not None

        # Compare against what the SAME stamping function writes, rather than
        # hardcoding the metadata schema here (it would drift silently).
        reference: dict[str, _Any] = {}
        stamp_default_planting_date(reference, date.today())
        assert reference, "stamp_default_planting_date wrote nothing -- test is vacuous"
        assert item.metadata == reference

        # Close the loop: the growth model's own READER must see it. Comparing
        # writer-to-writer alone would still agree after a key rename inside
        # plant_instance, and the growth/shadow/heatmap/3D views would silently
        # stop engaging for new plants.
        assert planting_date_from_metadata(item.metadata) == date.today()
    finally:
        win._stop_agent_api()


def test_create_plant_inside_bed_links_it_to_the_bed(
    qtbot: Any, monkeypatch: Any
) -> None:
    """A plant created inside a bed is linked to it, and the link rides INSIDE
    the single create step (CreateItemCommand._auto_parent_plant) -- one undo
    both removes the plant and detaches it. An unlinked plant would leave
    exactly the stale parent/child state soil-mismatch diagnostics act on."""
    from uuid import UUID

    from open_garden_planner.core.object_types import ObjectType
    from open_garden_planner.ui.canvas.items import RectangleItem

    _discard_on_close(monkeypatch)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        bed = RectangleItem(500, 500, 400, 300, object_type=ObjectType.RAISED_BED)
        win.canvas_scene.addItem(bed)

        # Centre well inside the bed's interior (x:500-900, y:500-800).
        result = call_op(
            win, "create_object",
            object_type="PERENNIAL",
            x=700.0,
            y=650.0,
            width=None,
            height=None,
            radius=20.0,
            name=None,
            species=None,
        )

        assert result["new_parent_bed_id"] == str(bed.item_id)
        # No SECOND undo step was created -- the link is part of the create.
        assert result["bed_membership_changed"] is False
        plant = win.canvas_scene.find_item_by_id(UUID(result["item_id"]))
        assert plant is not None
        assert plant.parent_bed_id == bed.item_id
        assert plant.item_id in bed.child_item_ids

        # Exactly ONE undo step: it removes the plant AND detaches the link
        # (invariant #4 -- one agent write, one Ctrl+Z).
        win.canvas_view.command_manager.undo()
        assert win.canvas_scene.find_item_by_id(UUID(result["item_id"])) is None
        assert plant.item_id not in bed.child_item_ids
        assert win.canvas_view.command_manager.can_undo is False
    finally:
        win._stop_agent_api()


def test_create_plant_outside_any_bed_stays_unlinked(
    qtbot: Any, monkeypatch: Any
) -> None:
    """Control for the test above: no bed under it, so no second undo step."""
    from uuid import UUID

    from open_garden_planner.core.object_types import ObjectType
    from open_garden_planner.ui.canvas.items import RectangleItem

    _discard_on_close(monkeypatch)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        bed = RectangleItem(500, 500, 400, 300, object_type=ObjectType.RAISED_BED)
        win.canvas_scene.addItem(bed)

        result = call_op(
            win, "create_object",
            object_type="PERENNIAL",
            x=50.0,
            y=50.0,
            width=None,
            height=None,
            radius=20.0,
            name=None,
            species=None,
        )

        assert result["new_parent_bed_id"] is None
        assert result["bed_membership_changed"] is False
        plant = win.canvas_scene.find_item_by_id(UUID(result["item_id"]))
        assert plant is not None and plant.parent_bed_id is None
        win.canvas_view.command_manager.undo()
        assert win.canvas_view.command_manager.can_undo is False
    finally:
        win._stop_agent_api()


def test_created_object_centre_matches_what_the_read_layer_reports(
    qtbot: Any, monkeypatch: Any
) -> None:
    """The API speaks CENTRES in both directions: the x/y you pass in must be
    the x/y a follow-up read reports back, for round AND rectangular types.
    This is what pins the centre->anchor conversion end to end."""
    _discard_on_close(monkeypatch)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        tree = call_op(
            win, "create_object",
            object_type="TREE",
            x=321.0,
            y=654.0,
            width=None,
            height=None,
            radius=40.0,
            name=None,
            species=None,
        )
        assert tree["x"] == pytest.approx(321.0)
        assert tree["y"] == pytest.approx(654.0)

        bed = call_op(
            win, "create_object",
            object_type="GARDEN_BED",
            x=1000.0,
            y=2000.0,
            width=250.0,
            height=120.0,
            radius=None,
            name=None,
            species=None,
        )
        assert bed["x"] == pytest.approx(1000.0)
        assert bed["y"] == pytest.approx(2000.0)
    finally:
        win._stop_agent_api()


def test_created_object_lands_on_the_active_layer(qtbot: Any, monkeypatch: Any) -> None:
    from uuid import UUID

    _discard_on_close(monkeypatch)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        active = win.canvas_scene.active_layer
        assert active is not None, "fixture precondition: a layer is active"

        result = call_op(
            win, "create_object",
            object_type="CONTAINER",
            x=10.0,
            y=10.0,
            width=50.0,
            height=40.0,
            radius=None,
            name=None,
            species=None,
        )
        item = win.canvas_scene.find_item_by_id(UUID(result["item_id"]))
        assert item is not None
        assert item.layer_id == active.id
    finally:
        win._stop_agent_api()


def test_create_refuses_a_locked_active_layer(qtbot: Any, monkeypatch: Any) -> None:
    """The GUI can't draw onto a locked layer either (it clears the item flags).
    The agent bypasses selection entirely, so the lock is honoured explicitly --
    the same rule _resolve_agent_item enforces for move/delete."""
    _discard_on_close(monkeypatch)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    # Bound OUTSIDE the try: a failed assertion inside it would otherwise make
    # the finally clause raise AttributeError and mask the real failure.
    active = win.canvas_scene.active_layer
    assert active is not None, "fixture precondition: a layer is active"
    try:
        active.locked = True
        before = len(win.canvas_scene.items())

        with pytest.raises(ValueError, match="locked"):
            call_op(
                win, "create_object",
                object_type="TREE",
                x=10.0,
                y=10.0,
                width=None,
                height=None,
                radius=None,
                name=None,
                species=None,
            )

        # Refused means nothing was created and nothing is undoable.
        assert len(win.canvas_scene.items()) == before
        assert win.canvas_view.command_manager.can_undo is False
    finally:
        active.locked = False
        win._stop_agent_api()


def test_create_house_is_supported_and_creates_its_ridge_in_one_step(
    qtbot: Any, monkeypatch: Any
) -> None:
    from uuid import UUID

    _discard_on_close(monkeypatch)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        before = len(win.canvas_scene.items())
        result = call_op(
            win, "create_object",
            object_type="HOUSE",
            x=100.0,
            y=100.0,
            width=50.0,
            height=50.0,
            radius=None,
            name=None,
            species=None,
            points=None,
            text=None,
            box_dx=None,
            box_dy=None,
        )
        assert result["linked_items_created"] == 1
        assert len(win.canvas_scene.items()) == before + 2
        house = win.canvas_scene.find_item_by_id(UUID(result["item_id"]))
        assert house is not None
        ridge_id = UUID(house.metadata["ridge_item_id"])
        ridge = win.canvas_scene.find_item_by_id(ridge_id)
        assert ridge is not None

        # The house and ridge are one agent operation, hence one Ctrl+Z.
        win.canvas_view.command_manager.undo()
        assert win.canvas_scene.find_item_by_id(UUID(result["item_id"])) is None
        assert win.canvas_scene.find_item_by_id(ridge_id) is None
        assert win.canvas_view.command_manager.can_undo is False
    finally:
        win._stop_agent_api()


def test_create_object_families_use_loader_geometry_and_trellis_parents_plants(
    qtbot: Any, monkeypatch: Any
) -> None:
    """US-D2.5: family parameters reach the live app and preserve the Y-up frame."""
    from uuid import UUID

    from open_garden_planner.agent_api import queries
    from open_garden_planner.ui.canvas.items import CalloutItem, PolylineItem

    _discard_on_close(monkeypatch)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        polygon = call_op(
            win, "create_object",
            object_type="GENERIC_POLYGON",
            x=None,
            y=None,
            width=None,
            height=None,
            radius=None,
            name=None,
            species=None,
            points=[[100.0, 100.0], [180.0, 100.0], [140.0, 160.0]],
        )
        polygon_item = win.canvas_scene.find_item_by_id(UUID(polygon["item_id"]))
        assert polygon_item is not None
        assert [
            [point.x(), point.y()] for point in polygon_item.polygon()
        ] == [[100.0, 100.0], [180.0, 100.0], [140.0, 160.0]]

        fence = call_op(
            win, "create_object",
            object_type="FENCE",
            x=None,
            y=None,
            width=None,
            height=None,
            radius=None,
            name=None,
            species=None,
            points=[[220.0, 100.0], [300.0, 140.0]],
        )
        fence_item = win.canvas_scene.find_item_by_id(UUID(fence["item_id"]))
        assert isinstance(fence_item, PolylineItem)
        assert [(point.x(), point.y()) for point in fence_item.points] == [
            (220.0, 100.0),
            (300.0, 140.0),
        ]

        callout = call_op(
            win, "create_object",
            object_type="GENERIC_CALLOUT",
            x=350.0,
            y=200.0,
            width=None,
            height=None,
            radius=None,
            name=None,
            species=None,
            points=None,
            text="Check this area",
        )
        callout_item = win.canvas_scene.find_item_by_id(UUID(callout["item_id"]))
        assert isinstance(callout_item, CalloutItem)
        assert callout_item.content == "Check this area"
        assert callout_item.to_dict()["item_id"] == callout["item_id"]

        trellis = call_op(
            win, "create_object",
            object_type="TRELLIS",
            x=600.0,
            y=600.0,
            width=200.0,
            height=100.0,
            radius=None,
            name=None,
            species=None,
        )
        plant = call_op(
            win, "create_object",
            object_type="PERENNIAL",
            x=650.0,
            y=650.0,
            width=None,
            height=None,
            radius=15.0,
            name=None,
            species=None,
        )
        trellis_item = win.canvas_scene.find_item_by_id(UUID(trellis["item_id"]))
        plant_item = win.canvas_scene.find_item_by_id(UUID(plant["item_id"]))
        assert trellis_item is not None and plant_item is not None
        assert plant_item.parent_bed_id == trellis_item.item_id

        snapshot = win._project_manager.snapshot_dict(win.canvas_scene)
        inside = queries.objects_in(snapshot, str(trellis_item.item_id))
        assert any(obj.item_id == str(plant_item.item_id) for obj in inside)
    finally:
        win._stop_agent_api()


def test_create_through_the_bridge_wrapper_keeps_arguments_in_order(
    qtbot: Any, monkeypatch: Any
) -> None:
    """Exercise `_agent_create_object` -- the main-thread bridge wrapper the
    server actually calls -- rather than only `_do_agent_create_object`.

    Six of its eight parameters are `float | None` / `str | None`, so a
    width/height transposition anywhere along server -> provider -> wrapper is
    type-identical and would silently yield a 120x250 bed for a 250x120 request.
    Deliberately uses width != height so a swap cannot pass.
    """
    from uuid import UUID

    _discard_on_close(monkeypatch)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        result = call_op(
            win, "create_object",
            object_type="GARDEN_BED",
            x=400.0,
            y=300.0,
            width=250.0,
            height=120.0,
            radius=None,
            name="Long Bed",
            species=None,
        )
        item = win.canvas_scene.find_item_by_id(UUID(result["item_id"]))
        assert item is not None
        assert item.rect().width() == 250.0
        assert item.rect().height() == 120.0
        assert item.name == "Long Bed"
    finally:
        win._stop_agent_api()


def test_create_refuses_species_on_a_non_plant(qtbot: Any, monkeypatch: Any) -> None:
    """The one silent-ignore an otherwise loud tool would have had: a bed
    quietly dropping the species it was handed."""
    _discard_on_close(monkeypatch)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        before = len(win.canvas_scene.items())
        with pytest.raises(ValueError, match="not a plant"):
            call_op(
                win, "create_object",
                object_type="RAISED_BED",
                x=100.0,
                y=100.0,
                width=200.0,
                height=100.0,
                radius=None,
                name=None,
                species="Tomato",
            )
        assert len(win.canvas_scene.items()) == before
        assert win.canvas_view.command_manager.can_undo is False
    finally:
        win._stop_agent_api()


def test_create_refuses_an_absurd_plant_size(qtbot: Any, monkeypatch: Any) -> None:
    """radius=10000 (a 100 m tree) is the shape of a metres-for-centimetres
    slip. Unbounded, it reaches render_plant_pixmap's quadratic QImage on the
    Qt main thread (~2.3 GB / ~3 s measured at diameter 24000)."""
    _discard_on_close(monkeypatch)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        before = len(win.canvas_scene.items())
        with pytest.raises(ValueError, match="CENTIMETRES"):
            call_op(
                win, "create_object",
                object_type="TREE",
                x=100.0,
                y=100.0,
                width=None,
                height=None,
                radius=10000.0,
                name=None,
                species=None,
            )
        assert len(win.canvas_scene.items()) == before
        assert win.canvas_view.command_manager.can_undo is False
    finally:
        win._stop_agent_api()


def test_created_plant_with_known_species_is_auto_populated(
    qtbot: Any, monkeypatch: Any
) -> None:
    """Mirrors the drop path's populate_item_species_metadata call, so the plant
    detail panel and US-12.10d soil-mismatch warnings light up without the user
    having to click \"Suchen\"."""
    from uuid import UUID

    from open_garden_planner.services.bundled_species_db import lookup_species

    _discard_on_close(monkeypatch)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        # Pick the species straight from the bundled DB so the test can't drift
        # from whatever that database actually contains.
        if lookup_species("Tomato") is None:
            pytest.skip("bundled species DB has no 'Tomato' record to exercise")

        result = call_op(
            win, "create_object",
            object_type="PERENNIAL",
            x=10.0,
            y=10.0,
            width=None,
            height=None,
            radius=None,
            name=None,
            species="Tomato",
        )
        item = win.canvas_scene.find_item_by_id(UUID(result["item_id"]))
        assert item is not None
        assert item.plant_species == "Tomato"
        # populate_item_species_metadata filled the species block, not left it empty.
        assert item.metadata.get("plant_species")
    finally:
        win._stop_agent_api()


def test_do_agent_move_object_is_one_undoable_step(qtbot: Any, monkeypatch: Any) -> None:
    _discard_on_close(monkeypatch)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        item = _add_tree(win)
        start = item.sceneBoundingRect().center()

        result = call_op(win, "move_object", item_id=str(item.item_id), dx=40.0, dy=10.0)

        moved = item.sceneBoundingRect().center()
        assert moved.x() == start.x() + 40.0
        assert moved.y() == start.y() + 10.0
        assert result["action"] == "move"
        assert result["x"] == moved.x() and result["y"] == moved.y()
        assert result["children_moved"] == 0
        assert result["bed_membership_changed"] is False
        # Invariants #3/#4/#13: one undo step, it dirties the document, and
        # it reverses cleanly.
        assert win._project_manager.is_dirty
        assert win.canvas_view.command_manager.can_undo
        win.canvas_view.command_manager.undo()
        back = item.sceneBoundingRect().center()
        assert back.x() == start.x() and back.y() == start.y()
        assert win.canvas_view.command_manager.can_undo is False
    finally:
        win._stop_agent_api()


def test_move_bed_with_children_propagates_to_plants(qtbot: Any, monkeypatch: Any) -> None:
    """P0 regression: moving a bed must carry its contained plants along —
    mirroring CanvasView._propagate_bed_children_during_drag's release-time
    commit — not silently abandon them at their old position while
    child_item_ids still (falsely) claims they're inside the bed."""
    from open_garden_planner.core.object_types import ObjectType
    from open_garden_planner.ui.canvas.items import CircleItem, RectangleItem

    _discard_on_close(monkeypatch)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        bed = RectangleItem(100, 100, 400, 300, object_type=ObjectType.RAISED_BED)
        win.canvas_scene.addItem(bed)
        plant_a = CircleItem(200, 200, 20, object_type=ObjectType.TREE)
        plant_b = CircleItem(350, 250, 20, object_type=ObjectType.PERENNIAL)
        win.canvas_scene.addItem(plant_a)
        win.canvas_scene.addItem(plant_b)
        bed.add_child_id(plant_a.item_id)
        bed.add_child_id(plant_b.item_id)
        plant_a.parent_bed_id = bed.item_id
        plant_b.parent_bed_id = bed.item_id

        bed_start, a_start, b_start = bed.pos(), plant_a.pos(), plant_b.pos()

        result = call_op(win, "move_object", item_id=str(bed.item_id), dx=50.0, dy=30.0)

        assert result["children_moved"] == 2
        assert bed.pos() == bed_start + QPointF(50.0, 30.0)
        assert plant_a.pos() == a_start + QPointF(50.0, 30.0)
        assert plant_b.pos() == b_start + QPointF(50.0, 30.0)
        # One undo step restores the bed AND both plants together.
        assert win.canvas_view.command_manager.can_undo
        win.canvas_view.command_manager.undo()
        assert bed.pos() == bed_start
        assert plant_a.pos() == a_start
        assert plant_b.pos() == b_start
        assert win.canvas_view.command_manager.can_undo is False
    finally:
        win._stop_agent_api()


def test_move_plant_into_bed_reconciles_parent(qtbot: Any, monkeypatch: Any) -> None:
    """P1 regression: moving a plant across a bed boundary must reparent it —
    mirroring CanvasView._update_plant_bed_relationships — otherwise
    plants_in_bed/soil-mismatch diagnostics never see the new membership."""
    from open_garden_planner.core.object_types import ObjectType
    from open_garden_planner.ui.canvas.items import CircleItem, RectangleItem

    _discard_on_close(monkeypatch)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        bed = RectangleItem(500, 500, 400, 300, object_type=ObjectType.RAISED_BED)
        win.canvas_scene.addItem(bed)
        plant = CircleItem(50, 50, 20, object_type=ObjectType.TREE)
        win.canvas_scene.addItem(plant)
        assert plant.parent_bed_id is None

        # Move the plant's centre well inside the bed's interior (x:500-900, y:500-800).
        result = call_op(win, "move_object", item_id=str(plant.item_id), dx=620.0, dy=620.0)

        assert result["bed_membership_changed"] is True
        assert result["new_parent_bed_id"] == str(bed.item_id)
        assert plant.parent_bed_id == bed.item_id
        assert plant.item_id in bed.child_item_ids
        # Exactly one atomic undo step: undoes both the reparent and the move (#635).
        assert win.canvas_view.command_manager.can_undo
        win.canvas_view.command_manager.undo()
        assert plant.parent_bed_id is None
        assert plant.item_id not in bed.child_item_ids
        assert win.canvas_view.command_manager.can_undo is False
    finally:
        win._stop_agent_api()


def test_move_plant_out_of_bed_detaches_parent(qtbot: Any, monkeypatch: Any) -> None:
    """Mirror of the above: moving a plant OUT of its bed must detach it, not
    leave a stale parent_bed_id/child_item_ids link the diagnostics act on."""
    from open_garden_planner.core.object_types import ObjectType
    from open_garden_planner.ui.canvas.items import CircleItem, RectangleItem

    _discard_on_close(monkeypatch)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        bed = RectangleItem(500, 500, 400, 300, object_type=ObjectType.RAISED_BED)
        win.canvas_scene.addItem(bed)
        # Plant starts inside the bed and is already attached.
        plant = CircleItem(670, 620, 20, object_type=ObjectType.TREE)
        win.canvas_scene.addItem(plant)
        bed.add_child_id(plant.item_id)
        plant.parent_bed_id = bed.item_id

        # Move it far outside the bed.
        result = call_op(win, "move_object", item_id=str(plant.item_id), dx=-1000.0, dy=-1000.0)

        assert result["bed_membership_changed"] is True
        assert result["new_parent_bed_id"] is None
        assert plant.parent_bed_id is None
        assert plant.item_id not in bed.child_item_ids
    finally:
        win._stop_agent_api()


def _add_distance_constraint(win: GardenPlannerApp, item: Any, other_id: Any) -> None:
    """Attach a plain distance constraint between ``item`` and an arbitrary
    other UUID — mirrors the graph shape CanvasView's drag-release solver
    checks for, without needing a second real scene item."""
    from open_garden_planner.core.constraints import AnchorRef
    from open_garden_planner.core.measure_snapper import AnchorType

    graph = win.canvas_scene.constraint_graph
    graph.add_constraint(
        AnchorRef(item.item_id, AnchorType.CENTER),
        AnchorRef(other_id, AnchorType.CENTER),
        100.0,
    )


def test_move_object_carries_a_constraint_partner(qtbot: Any, monkeypatch: Any) -> None:
    """Before #825 a constrained item was refused; now it moves as the arrow keys move
    it: the partner follows in the same undo step and the constraint still holds."""
    from open_garden_planner.ui.constraint_presentation import constraint_satisfied

    _discard_on_close(monkeypatch)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        from open_garden_planner.core.constraints import AnchorRef
        from open_garden_planner.core.measure_snapper import AnchorType

        item = _add_tree(win)
        partner = _add_tree(win)
        partner.setPos(item.pos() + QPointF(100.0, 0.0))
        win.canvas_scene.constraint_graph.add_constraint(  # satisfied as drawn
            AnchorRef(item.item_id, AnchorType.CENTER),
            AnchorRef(partner.item_id, AnchorType.CENTER), 100.0)
        start, partner_start = QPointF(item.pos()), QPointF(partner.pos())

        result = call_op(win, "move_object", item_id=str(item.item_id), dx=40.0, dy=10.0)

        assert item.pos() == start + QPointF(40.0, 10.0)
        assert partner.pos() != partner_start, "the partner followed"
        assert {row["item_id"] for row in result["moved_objects"]} == {
            str(item.item_id), str(partner.item_id)}
        graph = win.canvas_scene.constraint_graph
        assert all(constraint_satisfied(win.canvas_scene, c)
                   for c in graph.constraints.values())
        win.canvas_view.command_manager.undo()
        assert item.pos() == start and partner.pos() == partner_start
        assert win.canvas_view.command_manager.can_undo is False
    finally:
        win._stop_agent_api()


def test_move_object_leaves_a_constrained_bed_child_where_it_is(
    qtbot: Any, monkeypatch: Any
) -> None:
    """A bed's plant with constraints of its own is not carried (#825): the arrow-key
    nudge leaves it where its constraint holds it, and so does the agent's move (before
    #825 the agent refused the whole move)."""
    from uuid import uuid4

    from open_garden_planner.core.object_types import ObjectType
    from open_garden_planner.ui.canvas.items import CircleItem, RectangleItem

    _discard_on_close(monkeypatch)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        bed = RectangleItem(100, 100, 400, 300, object_type=ObjectType.RAISED_BED)
        win.canvas_scene.addItem(bed)
        plant = CircleItem(200, 200, 20, object_type=ObjectType.TREE)
        win.canvas_scene.addItem(plant)
        bed.add_child_id(plant.item_id)
        plant.parent_bed_id = bed.item_id
        _add_distance_constraint(win, plant, uuid4())
        plant_start, bed_start = QPointF(plant.pos()), QPointF(bed.pos())

        result = call_op(win, "move_object", item_id=str(bed.item_id), dx=50.0, dy=30.0)

        assert result["children_moved"] == 0
        assert bed.pos() == bed_start + QPointF(50.0, 30.0)
        assert plant.pos() == plant_start
        assert win.canvas_view.command_manager.undo_depth == 1
    finally:
        win._stop_agent_api()


def test_delete_object_removes_constraints_referencing_item(
    qtbot: Any, monkeypatch: Any
) -> None:
    """Mirrors CanvasView._delete_selected_items: a dangling constraint
    referencing a deleted item's UUID must not survive the delete."""
    from uuid import uuid4

    _discard_on_close(monkeypatch)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        item = _add_tree(win)
        _add_distance_constraint(win, item, uuid4())
        graph = win.canvas_scene.constraint_graph
        assert graph.get_item_constraints(item.item_id)

        result = call_op(win, "delete_object", item_id=str(item.item_id))

        assert graph.get_item_constraints(item.item_id) == []
        assert result["constraints_removed"] == 1
    finally:
        win._stop_agent_api()


def test_delete_object_deletes_linked_roof_ridge(qtbot: Any, monkeypatch: Any) -> None:
    """Mirrors CanvasView._delete_selected_items's ridge_item_id expansion:
    deleting a HOUSE must also delete its linked roof ridge, not orphan it."""
    from PyQt6.QtCore import QPointF

    from open_garden_planner.core.object_types import ObjectType
    from open_garden_planner.ui.canvas.items import PolygonItem, PolylineItem

    _discard_on_close(monkeypatch)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        house = PolygonItem(
            [QPointF(0, 0), QPointF(500, 0), QPointF(500, 400), QPointF(0, 400)],
            object_type=ObjectType.HOUSE,
        )
        win.canvas_scene.addItem(house)
        ridge = PolylineItem(
            [QPointF(0, 200), QPointF(500, 200)], object_type=ObjectType.ROOF_RIDGE
        )
        win.canvas_scene.addItem(ridge)
        house.metadata["ridge_item_id"] = str(ridge.item_id)
        ridge_id = ridge.item_id

        result = call_op(win, "delete_object", item_id=str(house.item_id))

        assert win.canvas_scene.find_item_by_id(house.item_id) is None
        assert win.canvas_scene.find_item_by_id(ridge_id) is None
        assert result["linked_items_deleted"] == 1
        # One undo step restores both together.
        assert win.canvas_view.command_manager.can_undo
        win.canvas_view.command_manager.undo()
        assert win.canvas_scene.find_item_by_id(house.item_id) is not None
        assert win.canvas_scene.find_item_by_id(ridge_id) is not None
        assert win.canvas_view.command_manager.can_undo is False
    finally:
        win._stop_agent_api()


def test_delete_object_removes_a_grouped_houses_linked_ridge(
    qtbot: Any, monkeypatch: Any
) -> None:
    """A group's HOUSE is a child, not the resolved wrapper.

    The agent delete walked only the wrapper, so deleting a group removed the
    house but left its free-standing ridge — the same hole the GUI closed in
    ``CanvasView._delete_selected_items`` (round-5 review of #690).
    """
    from PyQt6.QtCore import QPointF

    from open_garden_planner.core.commands import GroupCommand
    from open_garden_planner.core.constraints import AnchorRef
    from open_garden_planner.core.measure_snapper import AnchorType
    from open_garden_planner.core.object_types import ObjectType
    from open_garden_planner.ui.canvas.items import PolygonItem, RectangleItem
    from open_garden_planner.ui.canvas.roof_ridge_link import build_linked_ridge

    _discard_on_close(monkeypatch)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        house = PolygonItem(
            [QPointF(0, 0), QPointF(500, 0), QPointF(500, 400), QPointF(0, 400)],
            object_type=ObjectType.HOUSE,
        )
        other = RectangleItem(600, 0, 50, 50)
        peer = RectangleItem(900, 0, 50, 50)
        win.canvas_scene.addItem(house)
        win.canvas_scene.addItem(other)
        win.canvas_scene.addItem(peer)
        ridge = build_linked_ridge(house, house.layer_id)
        assert ridge is not None
        win.canvas_scene.addItem(ridge)
        graph = win.canvas_scene.constraint_graph
        graph.add_constraint(
            AnchorRef(item_id=ridge.item_id, anchor_type=AnchorType.CENTER),
            AnchorRef(item_id=peer.item_id, anchor_type=AnchorType.CENTER),
            50.0,
        )
        GroupCommand(win.canvas_scene, [house, other]).execute()
        group = house.parentItem()
        assert group is not None

        result = call_op(win, "delete_object", item_id=str(group.item_id))

        assert win.canvas_scene.find_item_by_id(house.item_id) is None
        assert win.canvas_scene.find_item_by_id(ridge.item_id) is None
        assert graph.constraints == {}
        assert result["linked_items_deleted"] == 1
        assert result["constraints_removed"] == 1

        # ONE undo restores the group, its ridge and the ridge's constraint (#813:
        # deleting with constraints is one undo step).
        win.canvas_view.command_manager.undo()
        assert win.canvas_scene.find_item_by_id(group.item_id) is not None
        assert win.canvas_scene.find_item_by_id(ridge.item_id) is not None
        assert len(graph.constraints) == 1
        assert win.canvas_view.command_manager.can_undo is False
    finally:
        win._stop_agent_api()


def test_delete_object_removes_a_group_childs_constraint(
    qtbot: Any, monkeypatch: Any
) -> None:
    """The agent delete must walk the group's subtree like the GUI delete.

    Otherwise it leaves a constraint keyed to a child UUID no longer in the
    scene and writes a dangling anchor into the plan (round-7 review P1).
    """
    from open_garden_planner.core.commands import GroupCommand
    from open_garden_planner.core.constraints import AnchorRef
    from open_garden_planner.core.measure_snapper import AnchorType
    from open_garden_planner.ui.canvas.items import RectangleItem

    _discard_on_close(monkeypatch)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        child = RectangleItem(100, 100, 50, 50)
        peer = RectangleItem(300, 100, 50, 50)
        win.canvas_scene.addItem(child)
        win.canvas_scene.addItem(peer)
        graph = win.canvas_scene.constraint_graph
        graph.add_constraint(
            AnchorRef(item_id=child.item_id, anchor_type=AnchorType.CENTER),
            AnchorRef(item_id=peer.item_id, anchor_type=AnchorType.CENTER),
            50.0,
        )
        GroupCommand(win.canvas_scene, [child, peer]).execute()
        group = child.parentItem()
        assert group is not None

        result = call_op(win, "delete_object", item_id=str(group.item_id))

        assert graph.constraints == {}
        assert result["constraints_removed"] == 1
        # ONE undo restores the group and its child's constraint (#813).
        win.canvas_view.command_manager.undo()
        assert len(graph.constraints) == 1
        assert child.scene() is win.canvas_scene
        assert win.canvas_view.command_manager.can_undo is False
    finally:
        win._stop_agent_api()


def test_delete_refuses_a_journal_pin_but_move_and_place_take_it(qtbot: Any, monkeypatch: Any) -> None:
    """Journal pins have a ProjectData-linked delete path (pruning the note
    dict) that DeleteItemsCommand alone doesn't replicate — must be refused,
    not silently mishandled."""
    from open_garden_planner.ui.canvas.items.journal_pin_item import JournalPinItem

    _discard_on_close(monkeypatch)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        pin = JournalPinItem(100, 100, note_id="note-1")
        win.canvas_scene.addItem(pin)

        with pytest.raises(ValueError, match="journal pin"):
            call_op(win, "delete_object", item_id=str(pin.item_id))

        assert win.canvas_view.command_manager.can_undo is False
        # #820: a journal pin may be MOVED (every other write still refuses it)
        moved = call_op(win, "move_object", item_id=str(pin.item_id), dx=10.0, dy=10.0)
        assert (moved["x"], moved["y"]) == (110.0, 110.0)
        assert win.canvas_view.command_manager.undo_depth == 1
        placed = call_op(win, "set_object_position", item_id=str(pin.item_id), x=400.0, y=400.0)
        assert (placed["x"], placed["y"]) == (400.0, 400.0)
        assert win.canvas_view.command_manager.undo_depth == 2
    finally:
        win._stop_agent_api()


def test_move_and_delete_refuse_locked_layer_item(qtbot: Any, monkeypatch: Any) -> None:
    """The GUI enforces layer-lock by clearing ItemIsSelectable/ItemIsMovable,
    so a locked-layer item can't be moved or deleted at all. The agent resolves
    by UUID (bypassing selection), so it must honour the lock explicitly — a
    user who locked a layer to protect it expects nothing, agent included, to
    edit it."""
    from open_garden_planner.models.layer import Layer

    _discard_on_close(monkeypatch)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        locked = Layer(name="Locked", locked=True)
        win.canvas_scene.add_layer(locked)
        item = _add_tree(win)
        item.layer_id = locked.id
        start = item.pos()

        with pytest.raises(ValueError, match="locked layer"):
            call_op(win, "move_object", item_id=str(item.item_id), dx=40.0, dy=10.0)
        with pytest.raises(ValueError, match="locked layer"):
            call_op(win, "delete_object", item_id=str(item.item_id))

        assert item.pos() == start
        assert win.canvas_scene.find_item_by_id(item.item_id) is not None
        assert win.canvas_view.command_manager.can_undo is False

        # Unlocking makes it editable again.
        locked.locked = False
        result = call_op(win, "move_object", item_id=str(item.item_id), dx=40.0, dy=10.0)
        assert result["action"] == "move"
        assert item.pos() == start + QPointF(40.0, 10.0)
    finally:
        win._stop_agent_api()


def test_a_group_member_moves_but_is_not_deleted(qtbot: Any, monkeypatch: Any) -> None:
    """A group member is moved as the drill-down moves it (#825, FR-DRILL-02): inside
    its group, one undo step. Delete is still refused, as the GUI refuses it while a
    member is focused, and the refusal points at the group id."""
    from open_garden_planner.core.commands import GroupCommand
    from open_garden_planner.core.object_types import ObjectType
    from open_garden_planner.ui.canvas.items import CircleItem
    from open_garden_planner.ui.canvas.items.group_item import GroupItem

    _discard_on_close(monkeypatch)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        a = CircleItem(100, 100, 20, object_type=ObjectType.TREE)
        b = CircleItem(300, 100, 20, object_type=ObjectType.TREE)
        win.canvas_scene.addItem(a)
        win.canvas_scene.addItem(b)
        win.canvas_view.command_manager.execute(GroupCommand(win.canvas_scene, [a, b]))
        group = a.parentItem()
        assert isinstance(group, GroupItem)

        # A lone member moves inside its group; delete is refused, pointing at the group.
        member_start = QPointF(a.scenePos())
        call_op(win, "move_object", item_id=str(a.item_id), dx=40.0, dy=10.0)
        assert a.parentItem() is group
        assert a.scenePos() == member_start + QPointF(40.0, 10.0)
        win.canvas_view.command_manager.undo()
        assert a.scenePos() == member_start
        with pytest.raises(ValueError, match="member of a group"):
            call_op(win, "delete_object", item_id=str(a.item_id))

        # The group itself moves fine — Qt cascades to members natively.
        group_start = group.pos()
        result = call_op(win, "move_object", item_id=str(group.item_id), dx=40.0, dy=10.0)
        assert result["action"] == "move"
        assert group.pos() == group_start + QPointF(40.0, 10.0)
    finally:
        win._stop_agent_api()


def test_move_returned_center_matches_read_layer_with_badge(
    qtbot: Any, monkeypatch: Any
) -> None:
    """P2-1: the returned x/y must equal what get_object reports (the serialised
    geometry centre), not sceneBoundingRect().center() — which diverges for a
    plant showing the runtime-only antagonist badge (asymmetric boundingRect)."""
    from open_garden_planner.agent_api import queries

    _discard_on_close(monkeypatch)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        item = _add_tree(win)
        # Turn on the antagonist badge so boundingRect() is expanded asymmetrically.
        item.set_antagonist_warning(True)
        bbox_center = item.sceneBoundingRect().center()
        read_center = queries.object_center(win._project_manager._serialize_item(item))
        # Precondition: with the badge, the two centres genuinely disagree.
        assert (bbox_center.x(), bbox_center.y()) != read_center

        result = call_op(win, "move_object", item_id=str(item.item_id), dx=0.0, dy=0.0)

        # The tool reports the read-layer centre, not the bbox centre.
        expected = queries.object_center(win._project_manager._serialize_item(item))
        assert (result["x"], result["y"]) == expected
    finally:
        win._stop_agent_api()


def test_do_agent_delete_object_is_one_undoable_step(qtbot: Any, monkeypatch: Any) -> None:
    _discard_on_close(monkeypatch)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        item = _add_tree(win)
        item_id = item.item_id

        result = call_op(win, "delete_object", item_id=str(item_id))

        assert result["action"] == "delete"
        assert win.canvas_scene.find_item_by_id(item_id) is None
        assert win.canvas_view.command_manager.can_undo
        win.canvas_view.command_manager.undo()
        assert win.canvas_scene.find_item_by_id(item_id) is not None
    finally:
        win._stop_agent_api()


def test_resolve_agent_item_raises_on_unknown_or_bad_id(qtbot: Any) -> None:
    import pytest

    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        with pytest.raises(ValueError):
            resolve_item(op_context(win), "not-a-uuid")
        with pytest.raises(ValueError):
            resolve_item(op_context(win), "00000000-0000-0000-0000-000000000000")
    finally:
        win._stop_agent_api()


def test_agent_api_write_token_derives_from_running_server(qtbot: Any) -> None:
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        # No running server -> None.
        assert win._agent_server is None
        assert win.agent_api_write_token() is None

        # Running server with a write token -> that token.
        win._agent_server = _StubAgentServer(is_running=True, write_token="live-token")
        assert win.agent_api_write_token() == "live-token"

        # Running server with writes off (write_token None) -> None.
        win._agent_server = _StubAgentServer(is_running=True, write_token=None)
        assert win.agent_api_write_token() is None

        # Constructed but not running -> None even with a token.
        win._agent_server = _StubAgentServer(is_running=False, write_token="live-token")
        assert win.agent_api_write_token() is None
    finally:
        win._agent_server = None
        win._stop_agent_api()


def test_agent_api_write_token_ignores_settings_regenerated_without_restart(
    qtbot: Any,
) -> None:
    """P2-2: regenerating the token in Preferences persists a new settings value
    but does NOT restart the server. The client must be handed the token the
    live server still validates — the running server's, not settings'."""
    from open_garden_planner.app.settings import get_settings

    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        settings = get_settings()
        # Server is running with the token it was started with.
        win._agent_server = _StubAgentServer(is_running=True, write_token="original")
        # User regenerates in Preferences (settings changes, no restart yet).
        new_settings_token = settings.regenerate_agent_api_token()
        assert new_settings_token != "original"
        # The handed-out token stays the one the live server accepts.
        assert win.agent_api_write_token() == "original"
    finally:
        win._agent_server = None
        win._stop_agent_api()


# ---------------------------------------------------------------------------
# US-D2.2: resize_object / rotate_object orchestration
#
# These pin what the tools must do against the REAL app: centre preservation
# for every shape, the measured rotation sign, exactly one undo step each, and
# every refusal leaving BOTH the scene and the undo stack untouched.
# ---------------------------------------------------------------------------


def _add_bed(
    win: GardenPlannerApp,
    x: float = 500,
    y: float = 500,
    w: float = 400,
    h: float = 300,
) -> Any:
    from open_garden_planner.core.object_types import ObjectType
    from open_garden_planner.ui.canvas.items import RectangleItem

    bed = RectangleItem(x, y, w, h, object_type=ObjectType.RAISED_BED)
    win.canvas_scene.addItem(bed)
    return bed


def _scene_centre(item: Any) -> Any:
    return item.mapToScene(item.rect().center())


def test_resize_object_preserves_the_centre_and_is_one_undo_step(
    qtbot: Any, monkeypatch: Any
) -> None:
    """The contract the tool's docstring makes: absolute target dimensions, and
    the object's centre does not move. An agent reads x/y, resizes, and the
    coordinates it already holds are still correct."""
    _discard_on_close(monkeypatch)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        bed = _add_bed(win)
        before = _scene_centre(bed)

        result = call_op(
            win, "resize_object",
            item_id=str(bed.item_id),
            width=600.0,
            height=450.0,
            radius=None,
        )

        assert result["action"] == "resize"
        assert result["width"] == pytest.approx(600.0)
        assert result["height"] == pytest.approx(450.0)
        assert result["radius"] is None
        assert bed.rect().width() == pytest.approx(600.0)
        assert bed.rect().height() == pytest.approx(450.0)
        after = _scene_centre(bed)
        assert after.x() == pytest.approx(before.x())
        assert after.y() == pytest.approx(before.y())
        # The reported centre is the one the READ tools report (same source).
        assert result["x"] == pytest.approx(after.x())
        assert result["y"] == pytest.approx(after.y())

        assert win.canvas_view.command_manager.can_undo
        win.canvas_view.command_manager.undo()
        assert bed.rect().width() == pytest.approx(400.0)
        assert bed.rect().height() == pytest.approx(300.0)
        assert win.canvas_view.command_manager.can_undo is False
    finally:
        win._stop_agent_api()


def test_resize_object_one_axis_leaves_the_other_alone(
    qtbot: Any, monkeypatch: Any
) -> None:
    _discard_on_close(monkeypatch)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        bed = _add_bed(win)
        result = call_op(
            win, "resize_object",
            item_id=str(bed.item_id),
            width=600.0,
            height=None,
            radius=None,
        )
        assert bed.rect().width() == pytest.approx(600.0)
        assert bed.rect().height() == pytest.approx(300.0)
        assert result["height"] == pytest.approx(300.0)
    finally:
        win._stop_agent_api()


def test_resize_plant_keeps_its_bed_membership(qtbot: Any, monkeypatch: Any) -> None:
    """Resizing is not moving: a plant's parent link must survive it. A resize
    that silently reparented would corrupt the bed's capacity diagnostics."""
    from uuid import UUID

    _discard_on_close(monkeypatch)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        bed = _add_bed(win)
        created = call_op(
            win, "create_object",
            object_type="PERENNIAL",
            x=700.0,
            y=650.0,
            width=None,
            height=None,
            radius=20.0,
            name=None,
            species=None,
        )
        plant = win.canvas_scene.find_item_by_id(UUID(created["item_id"]))
        assert plant.parent_bed_id == bed.item_id

        result = call_op(
            win, "resize_object",
            item_id=created["item_id"],
            width=None,
            height=None,
            radius=45.0,
        )

        assert result["radius"] == pytest.approx(45.0)
        assert result["width"] is None and result["height"] is None
        assert plant.radius == pytest.approx(45.0)
        assert plant.parent_bed_id == bed.item_id
        assert plant.item_id in bed.child_item_ids
    finally:
        win._stop_agent_api()


def test_resize_object_refuses_a_vertex_backed_object(
    qtbot: Any, monkeypatch: Any
) -> None:
    """A polygon has no width/height box. Refuse by name -- a silent no-op would
    leave the agent believing it resized something."""
    from PyQt6.QtCore import QPointF as _QPointF

    from open_garden_planner.core.object_types import ObjectType
    from open_garden_planner.ui.canvas.items import PolygonItem

    _discard_on_close(monkeypatch)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        polygon = PolygonItem(
            [_QPointF(0, 0), _QPointF(200, 0), _QPointF(100, 150)],
            object_type=ObjectType.GARDEN_BED,
        )
        win.canvas_scene.addItem(polygon)
        with pytest.raises(ValueError, match="vertex-backed") as exc:
            call_op(
                win, "resize_object",
                item_id=str(polygon.item_id),
                width=300.0,
                height=300.0,
                radius=None,
            )
        # The message must name the type and say what IS true of it, not assert
        # a reason that only fits some of the objects reaching this branch (a
        # text label and a group also lack a width/height box and are not
        # vertex-backed) -- senior-review finding on this PR.
        assert "GARDEN_BED" in str(exc.value)
        assert win.canvas_view.command_manager.can_undo is False
    finally:
        win._stop_agent_api()


def test_resize_and_rotate_follow_the_handles_on_a_constrained_object(
    qtbot: Any, monkeypatch: Any
) -> None:
    """#825: the resize handle refuses an object with a DISTANCE constraint, and so does
    resize_object; the rotation handle turns it (centre to centre holds), and so does
    rotate_object, as one undo step."""
    _discard_on_close(monkeypatch)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        bed = _add_bed(win)
        other = _add_bed(win, x=1500, y=1500)
        _add_distance_constraint(win, bed, other.item_id)
        before_rect = bed.rect()

        with pytest.raises(ValueError, match="DISTANCE"):
            call_op(
                win, "resize_object",
                item_id=str(bed.item_id),
                width=600.0,
                height=450.0,
                radius=None,
            )
        assert bed.rect() == before_rect
        assert win.canvas_view.command_manager.can_undo is False

        result = call_op(win, "rotate_object", item_id=str(bed.item_id), angle=90.0, relative=False)
        assert result["rotation_deg"] == pytest.approx(90.0)
        assert win.canvas_view.command_manager.undo_depth == 1
    finally:
        win._stop_agent_api()


def test_resize_refusals_leave_scene_and_undo_stack_untouched(
    qtbot: Any, monkeypatch: Any
) -> None:
    """Every refusal path, asserted rather than assumed: a tool that
    half-applies and then raises passes a happy-path test perfectly."""
    _discard_on_close(monkeypatch)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        bed = _add_bed(win)
        item_id = str(bed.item_id)
        before_rect = bed.rect()
        before_pos = bed.pos()

        for kwargs in (
            {"width": 0.0, "height": None, "radius": None},
            {"width": -5.0, "height": None, "radius": None},
            {"width": float("nan"), "height": None, "radius": None},
            {"width": None, "height": None, "radius": 50.0},  # radius on a rect
            {"width": None, "height": None, "radius": None},  # nothing at all
            {"width": 1_000_000.0, "height": None, "radius": None},  # absurd
        ):
            with pytest.raises(ValueError):
                call_op(win, "resize_object", item_id=item_id, **kwargs)

        assert bed.rect() == before_rect
        assert bed.pos() == before_pos
        assert win.canvas_view.command_manager.can_undo is False
    finally:
        win._stop_agent_api()


def test_rotate_object_absolute_vs_relative(qtbot: Any, monkeypatch: Any) -> None:
    """Absolute is idempotent, relative accumulates -- the distinction an agent
    has to be able to rely on to correct an angle without compounding it."""
    _discard_on_close(monkeypatch)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        bed = _add_bed(win)
        item_id = str(bed.item_id)

        call_op(win, "rotate_object", item_id=item_id, angle=90.0, relative=False)
        result = call_op(win, "rotate_object", item_id=item_id, angle=90.0, relative=False)
        assert result["rotation_deg"] == pytest.approx(90.0)
        assert bed.rotation_angle == pytest.approx(90.0)

        result = call_op(win, "rotate_object", item_id=item_id, angle=90.0, relative=True)
        assert result["rotation_deg"] == pytest.approx(180.0)
        assert bed.rotation_angle == pytest.approx(180.0)
    finally:
        win._stop_agent_api()


def test_a_refused_agent_group_turn_leaves_no_plan_and_a_turn_then_undo(
    qtbot: Any, monkeypatch: Any
) -> None:
    """The real group endpoint: refuse, then turn, then undo (#1022 review).

    A refused request must not leave ``_rotation_plan_active`` set, or every
    later turn reports "already in progress"; building the plan by hand in a
    canvas-only test cannot catch that.
    """
    from uuid import uuid4

    from open_garden_planner.core.commands import GroupCommand

    _discard_on_close(monkeypatch)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        first = _add_bed(win, 300, 300, 200, 150)
        second = _add_bed(win, 700, 300, 200, 150)
        win.canvas_view.command_manager.execute(
            GroupCommand(win.canvas_scene, [first, second])
        )
        group = first.parentItem()
        _add_distance_constraint(win, first, uuid4())
        depth = len(win.canvas_view.command_manager._undo_stack)

        with pytest.raises(ValueError, match="constrained member"):
            call_op(win, "rotate_object", item_id=str(group.item_id), angle=90.0, relative=False)
        assert group.rotation_angle == pytest.approx(0.0)
        assert group._rotation_plan_active is False
        assert len(win.canvas_view.command_manager._undo_stack) == depth

        win.canvas_scene.constraint_graph.clear()
        result = call_op(
            win, "rotate_object",
            item_id=str(group.item_id),
            angle=37.0,
            relative=False,
        )
        assert result["rotation_deg"] == pytest.approx(37.0)
        assert group.rotation_angle == pytest.approx(37.0)
        assert group._rotation_plan_active is False
        assert group._pivot_initialized is True
        pivot = QPointF(group.transformOriginPoint())
        assert len(win.canvas_view.command_manager._undo_stack) == depth + 1

        win.canvas_view.command_manager.undo()
        assert group.rotation_angle == pytest.approx(0.0)
        assert group._pivot_initialized is False
        assert len(win.canvas_view.command_manager._undo_stack) == depth
        win.canvas_view.command_manager.redo()
        assert group.rotation_angle == pytest.approx(37.0)
        assert group.transformOriginPoint() == pivot

        # A redo after the frame centre moved must reuse the pivot it chose,
        # not recompute one from the edited member (#1022 review).
        win.canvas_view.command_manager.undo()
        assert group._pivot_initialized is False
        first.setPos(first.pos() + QPointF(50.0, 0.0))
        win.canvas_view.command_manager.redo()
        assert group.transformOriginPoint() == pivot
    finally:
        win._stop_agent_api()


def test_a_zero_angle_agent_turn_changes_nothing(
    qtbot: Any, monkeypatch: Any
) -> None:
    """A fresh group stays fresh: no pivot, no command, no link pass."""
    from open_garden_planner.core.commands import GroupCommand

    _discard_on_close(monkeypatch)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        first = _add_bed(win, 300, 300, 200, 150)
        second = _add_bed(win, 700, 300, 200, 150)
        win.canvas_view.command_manager.execute(
            GroupCommand(win.canvas_scene, [first, second])
        )
        group = first.parentItem()
        depth = len(win.canvas_view.command_manager._undo_stack)

        result = call_op(
            win, "rotate_object",
            item_id=str(group.item_id),
            angle=0.0,
            relative=False,
        )
        assert result["rotation_deg"] == pytest.approx(0.0)
        assert result["undo_description"] == "No change"
        assert group._pivot_initialized is False
        assert group._rotation_plan_active is False
        assert len(win.canvas_view.command_manager._undo_stack) == depth

        result = call_op(
            win, "rotate_object",
            item_id=str(group.item_id),
            angle=0.0000005,
            relative=False,
        )
        assert result["undo_description"] == "No change"
        assert group._pivot_initialized is False
        assert len(win.canvas_view.command_manager._undo_stack) == depth

        group._apply_rotation(-30.0)
        depth = len(win.canvas_view.command_manager._undo_stack)
        result = call_op(
            win, "rotate_object",
            item_id=str(group.item_id),
            angle=330.0,
            relative=False,
        )
        assert result["rotation_deg"] == pytest.approx(330.0)
        assert result["undo_description"] == "No change"
        assert len(win.canvas_view.command_manager._undo_stack) == depth
    finally:
        win._stop_agent_api()


def test_a_sub_tolerance_target_cannot_leave_an_unsaved_angle(
    qtbot: Any, monkeypatch: Any, tmp_path: Any
) -> None:
    """An accepted turn must always be above the persisted zero tolerance."""
    from open_garden_planner.core.commands import GroupCommand, UngroupCommand
    from open_garden_planner.core.project import ProjectManager
    from open_garden_planner.ui.canvas.canvas_scene import CanvasScene

    _discard_on_close(monkeypatch)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        first = _add_bed(win, 300, 300, 200, 150)
        second = _add_bed(win, 700, 300, 200, 150)
        win.canvas_view.command_manager.execute(
            GroupCommand(win.canvas_scene, [first, second])
        )
        group = first.parentItem()
        depth = len(win.canvas_view.command_manager._undo_stack)

        call_op(win, "rotate_object", item_id=str(group.item_id), angle=2e-6, relative=False)
        assert group.rotation_angle == pytest.approx(2e-6)
        assert len(win.canvas_view.command_manager._undo_stack) == depth + 1

        target = tmp_path / "tiny-group.ogp"
        ProjectManager().save(win.canvas_scene, target)
        loaded_scene = CanvasScene(width_cm=5000, height_cm=3000)
        ProjectManager().load(loaded_scene, target)
        loaded_group = loaded_scene.find_item_by_id(group.item_id)
        assert loaded_group is not None
        assert loaded_group.rotation_angle == pytest.approx(2e-6)

        call_op(win, "rotate_object", item_id=str(group.item_id), angle=5e-7, relative=False)
        assert group.rotation_angle == pytest.approx(0.0)
        assert group.is_turned() is False
        assert len(win.canvas_view.command_manager._undo_stack) == depth + 2

        ProjectManager().save(win.canvas_scene, target)
        loaded_again = CanvasScene(width_cm=5000, height_cm=3000)
        ProjectManager().load(loaded_again, target)
        reloaded = loaded_again.find_item_by_id(group.item_id)
        assert reloaded is not None
        assert reloaded.rotation_angle == pytest.approx(0.0)
        UngroupCommand(loaded_again, reloaded).execute()
    finally:
        win._stop_agent_api()


def test_an_agent_tiny_turn_records_a_follower_at_the_pivot(
    qtbot: Any, monkeypatch: Any, tmp_path: Any
) -> None:
    """A follower exactly on the pivot changes only its angle; undo must see it."""
    from open_garden_planner.core.commands import GroupCommand
    from open_garden_planner.core.object_types import ObjectType
    from open_garden_planner.core.project import ProjectManager
    from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
    from open_garden_planner.ui.canvas.items import CircleItem

    _discard_on_close(monkeypatch)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        bed = _add_bed(win, 300, 300, 200, 150)
        peer = _add_bed(win, 700, 300, 200, 150)
        win.canvas_view.command_manager.execute(
            GroupCommand(win.canvas_scene, [bed, peer])
        )
        group = bed.parentItem()
        plant = CircleItem(
            0.0, 0.0, 15.0, object_type=ObjectType.PERENNIAL
        )
        win.canvas_scene.addItem(plant)
        plant.parent_bed_id = bed.item_id
        bed.add_child_id(plant.item_id)
        pivot = group.rotation_pivot_scene()
        plant.setPos(pivot - plant.rect().center())
        start_angle = plant.rotation_angle

        call_op(win, "rotate_object", item_id=str(group.item_id), angle=0.005, relative=False)
        assert group.rotation_angle == pytest.approx(0.005)
        assert plant.rotation_angle == pytest.approx(start_angle + 0.005)

        win.canvas_view.command_manager.undo()
        assert plant.rotation_angle == pytest.approx(start_angle)
        win.canvas_view.command_manager.redo()
        assert plant.rotation_angle == pytest.approx(start_angle + 0.005)

        target = tmp_path / "tiny-follower.ogp"
        ProjectManager().save(win.canvas_scene, target)
        loaded_scene = CanvasScene(width_cm=5000, height_cm=3000)
        ProjectManager().load(loaded_scene, target)
        loaded_plant = loaded_scene.find_item_by_id(plant.item_id)
        assert loaded_plant is not None
        assert loaded_plant.rotation_angle == pytest.approx(start_angle + 0.005)
    finally:
        win._stop_agent_api()


def test_rotate_object_direction_is_counter_clockwise(
    qtbot: Any, monkeypatch: Any
) -> None:
    """Asserted against a measured CORNER POSITION, not the stored angle: the
    angle tells you nothing about which way it turned, and "which way" is the
    promise the tool's docstring makes. Issue #267 is what happens when a
    docstring states a frame the code does not honour."""
    from PyQt6.QtCore import QPointF as _QPointF

    _discard_on_close(monkeypatch)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        bed = _add_bed(win, x=1000, y=1000, w=400, h=80)  # long axis points EAST
        rect = bed.rect()
        east_tip = _QPointF(rect.x() + rect.width(), rect.y() + rect.height() / 2)
        centre_before = _scene_centre(bed)
        assert bed.mapToScene(east_tip).x() > centre_before.x()

        call_op(win, "rotate_object", item_id=str(bed.item_id), angle=90.0, relative=False)

        after = bed.mapToScene(east_tip)
        centre_after = _scene_centre(bed)
        # CAD Y-up (ADR-002): a larger y is further NORTH.
        assert after.y() > centre_after.y() + 1.0, (
            "+90 must turn an east-pointing object NORTH (counter-clockwise) -- "
            "the rotate_object docstring says so in exactly those words"
        )
    finally:
        win._stop_agent_api()


def test_rotate_object_is_one_undo_step_and_restores_the_angle(
    qtbot: Any, monkeypatch: Any
) -> None:
    _discard_on_close(monkeypatch)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        bed = _add_bed(win)
        call_op(win, "rotate_object", item_id=str(bed.item_id), angle=37.0, relative=False)
        assert bed.rotation_angle == pytest.approx(37.0)
        assert win.canvas_view.command_manager.can_undo
        win.canvas_view.command_manager.undo()
        assert bed.rotation_angle == pytest.approx(0.0)
        assert win.canvas_view.command_manager.can_undo is False
    finally:
        win._stop_agent_api()


def test_rotate_object_refuses_a_non_finite_angle(
    qtbot: Any, monkeypatch: Any
) -> None:
    _discard_on_close(monkeypatch)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        bed = _add_bed(win)
        with pytest.raises(ValueError, match="finite"):
            call_op(
                win, "rotate_object",
                item_id=str(bed.item_id),
                angle=float("inf"),
                relative=False,
            )
        assert bed.rotation_angle == pytest.approx(0.0)
        assert win.canvas_view.command_manager.can_undo is False
    finally:
        win._stop_agent_api()


def test_resize_and_rotate_refuse_locked_layer_item(
    qtbot: Any, monkeypatch: Any
) -> None:
    """The shared _resolve_agent_item chokepoint must apply to the new tools
    too -- this is the test that fails if a future tool resolves items itself."""
    from open_garden_planner.models.layer import Layer

    _discard_on_close(monkeypatch)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        locked = Layer(name="Locked", locked=True)
        win.canvas_scene.add_layer(locked)
        bed = _add_bed(win)
        bed.layer_id = locked.id

        with pytest.raises(ValueError, match="locked layer"):
            call_op(
                win, "resize_object",
                item_id=str(bed.item_id),
                width=600.0,
                height=450.0,
                radius=None,
            )
        with pytest.raises(ValueError, match="locked layer"):
            call_op(win, "rotate_object", item_id=str(bed.item_id), angle=90.0, relative=False)
        assert win.canvas_view.command_manager.can_undo is False
    finally:
        win._stop_agent_api()


# ---------------------------------------------------------------------------
# US-D2.3: set_species / set_parent_bed orchestration
# ---------------------------------------------------------------------------


def test_set_species_populates_a_hand_drawn_plant(
    qtbot: Any, monkeypatch: Any
) -> None:
    """The gap this closes: a plant the user drew by hand has no species, so
    none of the species-driven features apply to it. Assigning one must go
    through the SAME helper the plant panel and species search use (#213)."""
    _discard_on_close(monkeypatch)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        plant = _add_tree(win)
        result = call_op(
            win, "set_species",
            item_id=str(plant.item_id),
            species="Tomato",
            apply_database_size=True,
        )

        assert result["action"] == "set_species"
        assert result["species_key"]
        assert plant.metadata.get("plant_species")
        assert win.canvas_view.command_manager.can_undo
        win.canvas_view.command_manager.undo()
        assert plant.metadata.get("plant_species") is None
        assert win.canvas_view.command_manager.can_undo is False
    finally:
        win._stop_agent_api()


def test_set_species_adopts_the_database_footprint(
    qtbot: Any, monkeypatch: Any
) -> None:
    """As in the app: the drawn footprint takes the species' real mature size.
    This is the visible half of issue #213's design, and it must not differ
    between the GUI and the agent."""
    from open_garden_planner.core.plant_sizing import db_spacing_radius_cm
    from open_garden_planner.services.bundled_species_db import (
        lookup_species,
        merge_calendar_data,
    )

    _discard_on_close(monkeypatch)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        plant = _add_tree(win)
        before_radius = plant.radius
        expected = db_spacing_radius_cm(
            merge_calendar_data(dict(lookup_species("Tomato")))
        )
        assert expected is not None and expected != before_radius

        call_op(
            win, "set_species",
            item_id=str(plant.item_id),
            species="Tomato",
            apply_database_size=True,
        )
        assert plant.radius == pytest.approx(expected)

        win.canvas_view.command_manager.undo()
        assert plant.radius == pytest.approx(before_radius)
    finally:
        win._stop_agent_api()


def test_set_species_none_clears_it(qtbot: Any, monkeypatch: Any) -> None:
    _discard_on_close(monkeypatch)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        plant = _add_tree(win)
        call_op(
            win, "set_species",
            item_id=str(plant.item_id),
            species="Tomato",
            apply_database_size=True,
        )
        result = call_op(
            win, "set_species",
            item_id=str(plant.item_id),
            species=None,
            apply_database_size=True,
        )

        assert result["species_key"] is None
        assert plant.metadata.get("plant_species") is None
        # Still exactly one undo step for the clear.
        win.canvas_view.command_manager.undo()
        assert plant.metadata.get("plant_species") is not None
    finally:
        win._stop_agent_api()


def test_set_species_refuses_an_unknown_name_and_a_non_plant(
    qtbot: Any, monkeypatch: Any
) -> None:
    _discard_on_close(monkeypatch)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        plant = _add_tree(win)
        bed = _add_bed(win)

        with pytest.raises(ValueError, match="bundled database"):
            call_op(
                win, "set_species",
                item_id=str(plant.item_id),
                species="Nonexistent Plant",
                apply_database_size=True,
            )
        with pytest.raises(ValueError, match="not a plant"):
            call_op(
                win, "set_species",
                item_id=str(bed.item_id),
                species="Tomato",
                apply_database_size=True,
            )

        assert plant.metadata.get("plant_species") is None
        assert win.canvas_view.command_manager.can_undo is False
    finally:
        win._stop_agent_api()


def test_set_parent_bed_links_a_plant_already_sitting_inside_a_bed(
    qtbot: Any, monkeypatch: Any
) -> None:
    """The exact state move_object cannot reach: the plant is already inside the
    bed geometrically, so no move crosses a boundary, yet it is unlinked."""
    _discard_on_close(monkeypatch)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        bed = _add_bed(win)
        plant = _add_tree(win)
        plant.setPos(700 - plant.rect().center().x(), 650 - plant.rect().center().y())
        assert plant.parent_bed_id is None

        result = call_op(win, "set_parent_bed", item_id=str(plant.item_id), bed_id=str(bed.item_id))

        assert result["action"] == "set_parent_bed"
        assert result["bed_membership_changed"] is True
        assert result["new_parent_bed_id"] == str(bed.item_id)
        assert result["link_is_geometric"] is True
        assert plant.parent_bed_id == bed.item_id
        assert plant.item_id in bed.child_item_ids
        assert plant.zValue() > bed.zValue()

        win.canvas_view.command_manager.undo()
        assert plant.parent_bed_id is None
        assert plant.item_id not in bed.child_item_ids
        assert win.canvas_view.command_manager.can_undo is False
    finally:
        win._stop_agent_api()


def test_set_parent_bed_does_not_move_the_plant(
    qtbot: Any, monkeypatch: Any
) -> None:
    """A link change only -- the whole point of having this tool separate from
    move_object."""
    _discard_on_close(monkeypatch)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        bed = _add_bed(win)
        plant = _add_tree(win)
        before = plant.pos()
        call_op(win, "set_parent_bed", item_id=str(plant.item_id), bed_id=str(bed.item_id))
        assert plant.pos() == before
    finally:
        win._stop_agent_api()


def test_set_parent_bed_reports_a_non_geometric_link(
    qtbot: Any, monkeypatch: Any
) -> None:
    """Linking a plant that sits OUTSIDE the bed is deliberately allowed (the
    app's own Link action allows it), but the result says so."""
    _discard_on_close(monkeypatch)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        bed = _add_bed(win)
        plant = _add_tree(win)  # at (300, 300), well outside the bed
        result = call_op(win, "set_parent_bed", item_id=str(plant.item_id), bed_id=str(bed.item_id))
        assert result["link_is_geometric"] is False
        assert plant.parent_bed_id == bed.item_id
    finally:
        win._stop_agent_api()


def test_set_parent_bed_detaches_and_restores_the_original_z(
    qtbot: Any, monkeypatch: Any
) -> None:
    """Linking never rewrites the plant's stacking rank (issue #338): while
    linked, the derive-only clamp lifts the plant above its bed; detaching
    drops it back to EXACTLY the z it had before -- pinned here because the
    agent is a caller of SetParentBedCommand."""
    _discard_on_close(monkeypatch)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        # Plant first so its rank is BELOW the bed's -- the clamp has work to do.
        plant = _add_tree(win)
        bed = _add_bed(win)
        rank_before = plant.stack_order
        z_before = plant.zValue()
        assert z_before < bed.zValue()

        call_op(win, "set_parent_bed", item_id=str(plant.item_id), bed_id=str(bed.item_id))
        assert plant.zValue() > bed.zValue()          # clamp lifts it while linked
        assert plant.stack_order == rank_before       # ...without touching its rank

        result = call_op(win, "set_parent_bed", item_id=str(plant.item_id), bed_id=None)

        assert result["new_parent_bed_id"] is None
        assert result["link_is_geometric"] is None
        assert plant.parent_bed_id is None
        assert plant.stack_order == rank_before
        assert plant.zValue() == pytest.approx(z_before)
    finally:
        win._stop_agent_api()


def test_set_parent_bed_accepts_a_trellis_but_refuses_a_house(
    qtbot: Any, monkeypatch: Any
) -> None:
    """Section 8.14 / ADR-017: TRELLIS is a plant parent but not a soil
    container. A HOUSE is neither, and must be refused by name."""
    from open_garden_planner.core.object_types import ObjectType
    from open_garden_planner.ui.canvas.items import RectangleItem

    _discard_on_close(monkeypatch)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        trellis = RectangleItem(2000, 2000, 200, 40, object_type=ObjectType.TRELLIS)
        house = RectangleItem(3000, 3000, 500, 400, object_type=ObjectType.HOUSE)
        win.canvas_scene.addItem(trellis)
        win.canvas_scene.addItem(house)
        plant = _add_tree(win)

        result = call_op(
            win, "set_parent_bed",
            item_id=str(plant.item_id),
            bed_id=str(trellis.item_id),
        )
        assert result["new_parent_bed_id"] == str(trellis.item_id)

        with pytest.raises(ValueError, match="HOUSE"):
            call_op(win, "set_parent_bed", item_id=str(plant.item_id), bed_id=str(house.item_id))
        assert plant.parent_bed_id == trellis.item_id
    finally:
        win._stop_agent_api()


def test_set_parent_bed_refuses_a_no_op_and_a_non_plant(
    qtbot: Any, monkeypatch: Any
) -> None:
    _discard_on_close(monkeypatch)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        bed = _add_bed(win)
        plant = _add_tree(win)

        with pytest.raises(ValueError, match="already unlinked"):
            call_op(win, "set_parent_bed", item_id=str(plant.item_id), bed_id=None)
        call_op(win, "set_parent_bed", item_id=str(plant.item_id), bed_id=str(bed.item_id))
        with pytest.raises(ValueError, match="already linked"):
            call_op(win, "set_parent_bed", item_id=str(plant.item_id), bed_id=str(bed.item_id))
        with pytest.raises(ValueError, match="not a plant"):
            call_op(win, "set_parent_bed", item_id=str(bed.item_id), bed_id=str(bed.item_id))
    finally:
        win._stop_agent_api()


def test_set_species_refuses_a_constrained_plant(
    qtbot: Any, monkeypatch: Any
) -> None:
    """Senior-review finding on this PR: set_species RESIZES the footprint (to
    the species' max_spread_cm), so it is a geometry mutation and must clear the
    same constraint gate resize_object does. Before the fix an agent refused by
    resize_object could get the identical resize through set_species instead —
    the shared gate with a door in it."""
    _discard_on_close(monkeypatch)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        plant = _add_tree(win)
        other = _add_bed(win, x=2000, y=2000)
        _add_distance_constraint(win, plant, other.item_id)
        radius_before = plant.radius

        # Since #825 the resize handle's rule: a DISTANCE blocks a resize.
        with pytest.raises(ValueError, match="DISTANCE"):
            call_op(
                win, "set_species",
                item_id=str(plant.item_id),
                species="Tomato",
                apply_database_size=True,
            )

        assert plant.radius == pytest.approx(radius_before)
        assert plant.metadata.get("plant_species") is None
        assert win.canvas_view.command_manager.can_undo is False

        # Clearing a species resizes nothing, so it is NOT gated — but this
        # plant has no species to clear, which is its own refusal.
        with pytest.raises(ValueError, match="no species to clear"):
            call_op(
                win, "set_species",
                item_id=str(plant.item_id),
                species=None,
                apply_database_size=True,
            )
    finally:
        win._stop_agent_api()


def test_set_species_refuses_a_no_op_clear(qtbot: Any, monkeypatch: Any) -> None:
    """Senior-review finding: FR-AGENT-16 claims both D2.3 tools refuse a
    state-changing call that would be a no-op, and set_parent_bed did — but
    set_species happily reported success and pushed a junk undo step for
    clearing a species that was never set."""
    _discard_on_close(monkeypatch)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        plant = _add_tree(win)
        with pytest.raises(ValueError, match="no species to clear"):
            call_op(
                win, "set_species",
                item_id=str(plant.item_id),
                species=None,
                apply_database_size=True,
            )
        assert win.canvas_view.command_manager.can_undo is False

        # And the real clear still works, exactly once.
        call_op(
            win, "set_species",
            item_id=str(plant.item_id),
            species="Tomato",
            apply_database_size=True,
        )
        call_op(
            win, "set_species",
            item_id=str(plant.item_id),
            species=None,
            apply_database_size=True,
        )
        assert plant.metadata.get("plant_species") is None
        with pytest.raises(ValueError, match="no species to clear"):
            call_op(
                win, "set_species",
                item_id=str(plant.item_id),
                species=None,
                apply_database_size=True,
            )
    finally:
        win._stop_agent_api()


def test_resize_refuses_an_extent_below_the_gui_minimum(
    qtbot: Any, monkeypatch: Any
) -> None:
    """Senior-review finding: require_positive accepted 0.001 cm, so an agent
    could create geometry the user cannot select or grab. The GUI floor is
    MINIMUM_SIZE_CM = 1.0 in the drag path and 1.0 in every panel spin box;
    D2.1's ethos is to bound agent input harder than the GUI, never softer."""
    _discard_on_close(monkeypatch)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        bed = _add_bed(win)
        before = bed.rect()

        with pytest.raises(ValueError, match="minimum"):
            call_op(
                win, "resize_object",
                item_id=str(bed.item_id),
                width=0.001,
                height=0.001,
                radius=None,
            )
        assert bed.rect() == before
        assert win.canvas_view.command_manager.can_undo is False

        # Exactly at the floor is accepted.
        call_op(win, "resize_object", item_id=str(bed.item_id), width=1.0, height=1.0, radius=None)
        assert bed.rect().width() == pytest.approx(1.0)
    finally:
        win._stop_agent_api()


# ---------------------------------------------------------------------------
# issue #338: arrange_object orchestration
#
# arrange_object routes through ui.canvas.arrange.build_arrange_command --
# the ONE apply seam every arrange surface shares (Edit menu, context menu,
# Properties panel, and this tool) -- so these pin the parts that are specific
# to the tool's own wrapper: the mode-string validation, the refusal-message
# mapping, and that _resolve_agent_item's shared refusals (locked layer) apply
# BEFORE build_arrange_command ever runs. The seam's own algorithm (block
# expansion, overlap stepping, every ArrangeOutcome) is unit-tested in
# tests/unit/test_stacking.py and does not need re-proving here.
#
# build_arrange_command requires items to sit on a REAL layer (its
# eligibility filter drops layer_id=None -- see ui/canvas/arrange.py), unlike
# _add_bed/_add_tree above which construct items with no layer at all. These
# tests therefore assign the scene's active layer explicitly.
# ---------------------------------------------------------------------------


def test_arrange_bed_send_to_back_keeps_plant_block_and_is_one_undo_step(
    qtbot: Any, monkeypatch: Any
) -> None:
    """A bed carries its contained plants along as one block -- mirroring
    build_arrange_command's contract that arranging a bed must not orphan the
    plants sitting on top of it -- and the whole block move is ONE undo step."""
    from open_garden_planner.core.object_types import ObjectType
    from open_garden_planner.ui.canvas.items import CircleItem, RectangleItem

    _discard_on_close(monkeypatch)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        scene = win.canvas_scene
        layer_id = scene.active_layer.id
        other = RectangleItem(  # a solid: what has no height lies under every solid
            50, 50, 100, 100, object_type=ObjectType.TABLE_RECTANGULAR, layer_id=layer_id
        )
        bed = RectangleItem(
            500, 500, 400, 300, object_type=ObjectType.RAISED_BED, layer_id=layer_id
        )
        plant_a = CircleItem(600, 600, 20, object_type=ObjectType.TREE, layer_id=layer_id)
        plant_b = CircleItem(
            700, 650, 20, object_type=ObjectType.PERENNIAL, layer_id=layer_id
        )
        scene.addItem(other)
        scene.addItem(bed)
        scene.addItem(plant_a)
        scene.addItem(plant_b)
        bed.add_child_id(plant_a.item_id)
        bed.add_child_id(plant_b.item_id)
        plant_a.parent_bed_id = bed.item_id
        plant_b.parent_bed_id = bed.item_id
        # Precondition: "other" sits BEHIND the bed's block.
        order_before = scene._normalized_layer_order(layer_id)
        assert order_before == [other, bed, plant_a, plant_b]

        result = call_op(win, "arrange_object", item_id=str(bed.item_id), action="send_to_back")

        assert result["action"] == "arrange"
        assert result["stack_index"] == 0
        order_after = scene._normalized_layer_order(layer_id)
        # The bed's block (itself + both plants, relative order kept) is now
        # at the very back; "other" is pushed above it.
        assert order_after == [bed, plant_a, plant_b, other]

        assert win.canvas_view.command_manager.can_undo
        win.canvas_view.command_manager.undo()
        assert scene._normalized_layer_order(layer_id) == order_before
        assert win.canvas_view.command_manager.can_undo is False
    finally:
        win._stop_agent_api()


def test_arrange_plant_already_directly_above_its_bed_refuses(
    qtbot: Any, monkeypatch: Any
) -> None:
    """A plant can never be arranged below its own bed (the derive-only
    clamp) -- send_to_back on a plant that already sits directly above its
    bed is correctly a no-op refusal, not a phantom change."""
    from open_garden_planner.core.object_types import ObjectType
    from open_garden_planner.ui.canvas.items import CircleItem, RectangleItem

    _discard_on_close(monkeypatch)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        scene = win.canvas_scene
        layer_id = scene.active_layer.id
        bed = RectangleItem(
            500, 500, 400, 300, object_type=ObjectType.RAISED_BED, layer_id=layer_id
        )
        plant = CircleItem(600, 600, 20, object_type=ObjectType.TREE, layer_id=layer_id)
        scene.addItem(bed)
        scene.addItem(plant)
        bed.add_child_id(plant.item_id)
        plant.parent_bed_id = bed.item_id

        with pytest.raises(ValueError, match="already at the back"):
            call_op(win, "arrange_object", item_id=str(plant.item_id), action="send_to_back")

        assert win.canvas_view.command_manager.can_undo is False
    finally:
        win._stop_agent_api()


def test_arrange_object_refuses_locked_layer_before_any_change(
    qtbot: Any, monkeypatch: Any
) -> None:
    """The GUI enforces layer-lock by clearing item interaction flags; the
    agent resolves by UUID (bypassing selection), so _resolve_agent_item's
    lock check must run -- and must run BEFORE build_arrange_command, so a
    locked object is never even considered for reordering."""
    from open_garden_planner.core.object_types import ObjectType
    from open_garden_planner.ui.canvas.items import CircleItem

    _discard_on_close(monkeypatch)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        scene = win.canvas_scene
        layer_id = scene.active_layer.id
        item = CircleItem(300, 300, 20, object_type=ObjectType.TREE, layer_id=layer_id)
        scene.addItem(item)
        scene.get_layer_by_id(layer_id).locked = True
        scene._update_items_visibility()

        with pytest.raises(ValueError, match="locked layer"):
            call_op(win, "arrange_object", item_id=str(item.item_id), action="bring_to_front")

        assert win.canvas_view.command_manager.can_undo is False
    finally:
        win._stop_agent_api()


def test_arrange_object_refuses_journal_pin(qtbot: Any, monkeypatch: Any) -> None:
    """FR-STACK-07: arrange_object refuses a journal pin by name, the same
    way delete_object does (test_delete_refuses_a_journal_pin_but_move_and_place_take_it)
    -- _resolve_agent_item is the shared chokepoint, but the refusal wasn't
    separately pinned for arrange_object until this test (#338 final review)."""
    from open_garden_planner.ui.canvas.items.journal_pin_item import JournalPinItem

    _discard_on_close(monkeypatch)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        pin = JournalPinItem(100, 100, note_id="note-1")
        win.canvas_scene.addItem(pin)

        with pytest.raises(ValueError, match="journal pin"):
            call_op(win, "arrange_object", item_id=str(pin.item_id), action="bring_to_front")

        assert win.canvas_view.command_manager.can_undo is False
    finally:
        win._stop_agent_api()


def test_arrange_object_invalid_action_lists_allowed_values(
    qtbot: Any, monkeypatch: Any
) -> None:
    _discard_on_close(monkeypatch)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        item = _add_tree(win)

        with pytest.raises(ValueError) as exc_info:
            call_op(win, "arrange_object", item_id=str(item.item_id), action="not_a_real_action")
        message = str(exc_info.value)
        for allowed in (
            "bring_to_front",
            "bring_forward",
            "send_backward",
            "send_to_back",
        ):
            assert allowed in message

        assert win.canvas_view.command_manager.can_undo is False
    finally:
        win._stop_agent_api()


def test_arrange_object_stack_index_matches_read_side_with_arc_and_pin_present(
    qtbot: Any, monkeypatch: Any
) -> None:
    """review round 2, P0/P1-3 drift guard: the ``stack_index`` an
    ``arrange_object`` call returns must be IDENTICAL to what a follow-up
    ``get_object``/``list_objects`` read reports for that same item —
    ``_do_agent_arrange_object`` must derive it via the exact same
    ``agent_api.queries`` snapshot-based path the read tools use, not a
    second, independent derivation over the live scene that could silently
    drift from it.

    The scene mixes item kinds that exercise both round-2 findings at once:
    a bed with two plants, a lone shape (the item actually arranged — see
    note below), a journal pin (occupies a stack slot but is never itself
    arrangeable), and an ``ArcItem``. The arc is NOT the item ``arrange_object``
    is called on: ``CanvasScene.find_item_by_id`` (used by
    ``_resolve_agent_item``) only matches ``GardenItemMixin`` instances, and
    ``ArcItem``/``BezierItem`` are deliberately not one (own
    ``to_dict``/``from_dict``) — so no agent write tool can address an arc by
    id today. That is a pre-existing, separate gap from #338 (arcs were never
    agent-addressable at all, for any tool, before or after this feature) and
    out of this fix's scope. What #338 P0 *does* fix is that the arc must
    still be correctly ranked and show up with the right ``stack_index`` on
    the READ side (``get_object``/``list_objects``), which this test also
    checks.
    """
    from open_garden_planner.agent_api import queries
    from open_garden_planner.core.object_types import ObjectType
    from open_garden_planner.ui.canvas.items import ArcItem, CircleItem, RectangleItem
    from open_garden_planner.ui.canvas.items.journal_pin_item import JournalPinItem

    _discard_on_close(monkeypatch)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        scene = win.canvas_scene
        layer_id = scene.active_layer.id

        # Bottom to top by add order: shape, bed(+2 plants as a block), pin, arc.
        shape = RectangleItem(  # a solid: what has no height lies under every solid
            400, 400, 100, 100, object_type=ObjectType.TABLE_RECTANGULAR, layer_id=layer_id
        )
        scene.addItem(shape)

        bed = RectangleItem(
            0, 0, 200, 200, object_type=ObjectType.RAISED_BED, layer_id=layer_id
        )
        plant_a = CircleItem(50, 50, 20, object_type=ObjectType.TREE, layer_id=layer_id)
        plant_b = CircleItem(
            150, 50, 20, object_type=ObjectType.PERENNIAL, layer_id=layer_id
        )
        scene.addItem(bed)
        scene.addItem(plant_a)
        scene.addItem(plant_b)
        bed.add_child_id(plant_a.item_id)
        bed.add_child_id(plant_b.item_id)
        plant_a.parent_bed_id = bed.item_id
        plant_b.parent_bed_id = bed.item_id

        pin = JournalPinItem(300, 300, "note-1", layer_id=layer_id)
        scene.addItem(pin)

        arc = ArcItem(
            center=QPointF(500, 0),
            radius=30.0,
            start_deg=0.0,
            span_deg=90.0,
            layer_id=layer_id,
        )
        scene.addItem(arc)
        assert arc.stack_order is not None, "arc must be ranked on add (P0)"

        # Shape starts at the very back; bring it to the front.
        result = call_op(win, "arrange_object", item_id=str(shape.item_id), action="bring_to_front")
        assert result["action"] == "arrange"

        snapshot = call_op(win, "snapshot")
        detail = queries.get_object(snapshot, str(shape.item_id))
        assert detail is not None
        assert result["stack_index"] == detail.stack_index, (
            "arrange_object's returned stack_index must equal a follow-up "
            "get_object read for the same item -- the two must share one "
            "derivation (review round 2, P1-3)."
        )
        # It must actually be the topmost slot on its layer now.
        assert result["stack_index"] == len(scene._normalized_layer_order(layer_id)) - 1

        # The arc (untouched by this arrange call) must still report a
        # correct, non-null stack_index that matches its live scene
        # position -- proving P0's ranking fix reaches the read side too.
        arc_detail = queries.get_object(snapshot, str(arc.item_id))
        assert arc_detail is not None
        # rank order IS drawing order here because the layer holds no ground surface:
        # those are drawn first whatever their rank (canvas_scene.GROUND_Z_RANGE), and
        # stack_index follows the drawing (PR #584 manual pass)
        live_order = scene._normalized_layer_order(layer_id)
        assert arc_detail.stack_index == live_order.index(arc)

        # list_objects must agree with get_object, and the journal pin must
        # still hold its own slot in the same layer's ordering (occupies a
        # slot, is simply never itself the subject of arrange_object).
        refs = queries.list_objects(snapshot, layer=str(layer_id))
        by_id = {ref.item_id: ref.stack_index for ref in refs}
        assert by_id[str(shape.item_id)] == result["stack_index"]
        assert by_id[str(arc.item_id)] == arc_detail.stack_index
        assert by_id[str(pin.item_id)] is not None

        assert win.canvas_view.command_manager.can_undo is True
    finally:
        win._stop_agent_api()


# ---------------------------------------------------------------------------
# US-D2.4: layer tools — the app's own provider bodies, run directly on the
# main thread (no server), mirroring the D2.0-D2.3 test style above. The
# transport + auth contract for the same tools lives in
# test_agent_api_writes.py; the curated Layer mapping in
# tests/unit/test_agent_api_mapping.py.
# ---------------------------------------------------------------------------


def _add_named_layer(win: GardenPlannerApp, name: str, **kwargs: Any) -> Any:
    """Add a layer straight to the scene (test SETUP, not an agent op).

    Bypasses AddLayerCommand on purpose: these tests need pre-existing layer
    states (locked, hidden, non-active) that the agent tools deliberately
    cannot produce.
    """
    from open_garden_planner.models.layer import Layer

    layer = Layer(name=name, **kwargs)
    win.canvas_scene.add_layer(layer)
    return layer


def test_set_object_layer_moves_and_undo_restores_layer_and_rank(
    qtbot: Any, monkeypatch: Any
) -> None:
    """Acceptance: Ctrl+Z after set_object_layer restores the object's ORIGINAL
    layer — including when it started on a different layer from every other
    item — and its exact stacking rank within it (issue #338 semantics:
    MoveToLayerCommand snapshots (layer_id, stack_order) per item)."""
    _discard_on_close(monkeypatch)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        scene = win.canvas_scene
        base = scene.layers[0]
        other = _add_named_layer(win, "Other")

        lonely = _add_tree(win)  # alone on 'Other'
        lonely.layer_id = other.id
        scene._update_items_z_order()
        crowd = _add_tree(win)  # on the base layer
        crowd.layer_id = base.id
        original_rank = getattr(lonely, "stack_order", None)

        result = call_op(
            win, "set_object_layer",
            item_id=str(lonely.item_id),
            layer_id=str(base.id),
        )
        assert result["action"] == "set_object_layer"
        assert result["item_id"] == str(lonely.item_id)
        assert result["layer_id"] == str(base.id)
        assert result["undo_description"]
        assert lonely.layer_id == base.id

        # Exactly ONE undo step restores layer AND rank.
        assert win.canvas_view.command_manager.can_undo
        win.canvas_view.command_manager.undo()
        assert lonely.layer_id == other.id
        assert getattr(lonely, "stack_order", None) == original_rank
        assert win.canvas_view.command_manager.can_undo is False
    finally:
        win._stop_agent_api()


def test_set_object_layer_refusals_leave_scene_and_stack_untouched(
    qtbot: Any, monkeypatch: Any
) -> None:
    """Every refusal path asserted: locked source (the D2.0 chokepoint),
    locked TARGET, unknown/malformed layer id, and the loud no-op."""
    _discard_on_close(monkeypatch)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        scene = win.canvas_scene
        base = scene.layers[0]
        locked_target = _add_named_layer(win, "Locked target", locked=True)

        item = _add_tree(win)
        item.layer_id = base.id  # a bare test item has no layer of its own
        item_id = str(item.item_id)
        start_layer = item.layer_id

        # Locked TARGET layer: nothing may be moved onto it.
        with pytest.raises(ValueError, match="locked"):
            call_op(win, "set_object_layer", item_id=item_id, layer_id=str(locked_target.id))
        # Unknown and malformed layer ids.
        with pytest.raises(ValueError, match="No layer with id"):
            call_op(
                win, "set_object_layer",
                item_id=item_id,
                layer_id="bbbb0000-0000-0000-0000-000000000000",
            )
        with pytest.raises(ValueError, match="Not a valid layer id"):
            call_op(win, "set_object_layer", item_id=item_id, layer_id="not-a-uuid")
        # Loud no-op: already on that layer (set_parent_bed precedent — a
        # pushed no-op command would pollute the undo stack).
        with pytest.raises(ValueError, match="already on layer"):
            call_op(win, "set_object_layer", item_id=item_id, layer_id=str(item.layer_id))

        # Locked SOURCE layer: the shared D2.0 chokepoint re-asserted here so
        # this story cannot silently weaken it (issue #328 acceptance).
        locked_source = _add_named_layer(win, "Locked source", locked=True)
        protected = _add_tree(win)
        protected.layer_id = locked_source.id
        with pytest.raises(ValueError, match="locked layer"):
            call_op(win, "set_object_layer", item_id=str(protected.item_id), layer_id=str(base.id))
        assert protected.layer_id == locked_source.id

        assert item.layer_id == start_layer
        assert win.canvas_view.command_manager.can_undo is False
    finally:
        win._stop_agent_api()


def test_create_layer_activates_and_create_object_lands_on_it(
    qtbot: Any, monkeypatch: Any
) -> None:
    """Acceptance, end to end: create_layer adds at the TOP of the stack AND
    activates it, so a subsequent create_object lands there — that interaction
    is the whole point of the slice. Both steps are undoable, in order."""
    from uuid import UUID

    _discard_on_close(monkeypatch)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        scene = win.canvas_scene
        previous_active = scene.active_layer

        result = call_op(win, "create_layer", name="Agent Layer")
        assert result["action"] == "create_layer"
        assert result["item_id"] is None
        new_id = UUID(result["layer_id"])
        assert scene.layers[0].id == new_id  # top of the stack
        assert scene.active_layer.id == new_id  # and active

        created = call_op(
            win, "create_object",
            object_type="TREE",
            x=300.0,
            y=400.0,
            width=None,
            height=None,
            radius=None,
            name=None,
            species=None,
        )
        item = scene.find_item_by_id(UUID(created["item_id"]))
        assert item.layer_id == new_id  # landed on the agent's new layer

        # Two undo steps in reverse order: the tree, then the layer (which
        # also restores the PREVIOUSLY active layer — AddLayerCommand's own
        # snapshot).
        win.canvas_view.command_manager.undo()
        assert scene.find_item_by_id(UUID(created["item_id"])) is None
        win.canvas_view.command_manager.undo()
        assert scene.get_layer_by_id(new_id) is None
        assert scene.active_layer is previous_active
        assert win.canvas_view.command_manager.can_undo is False
    finally:
        win._stop_agent_api()


def test_create_layer_refuses_an_empty_name(qtbot: Any, monkeypatch: Any) -> None:
    _discard_on_close(monkeypatch)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        before = len(win.canvas_scene.layers)
        for bad in ("", "   ", "\t\n"):
            with pytest.raises(ValueError, match="at least one character"):
                call_op(win, "create_layer", name=bad)
        assert len(win.canvas_scene.layers) == before
        assert win.canvas_view.command_manager.can_undo is False
    finally:
        win._stop_agent_api()


def test_rename_layer_round_trips_and_refuses_no_ops(
    qtbot: Any, monkeypatch: Any
) -> None:
    _discard_on_close(monkeypatch)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        layer = win.canvas_scene.layers[0]
        old_name = layer.name

        result = call_op(win, "rename_layer", layer_id=str(layer.id), name="  Vegetables  ")
        assert result["action"] == "rename_layer"
        assert layer.name == "Vegetables"  # stripped

        with pytest.raises(ValueError, match="already has that name"):
            call_op(win, "rename_layer", layer_id=str(layer.id), name="Vegetables")
        with pytest.raises(ValueError, match="at least one character"):
            call_op(win, "rename_layer", layer_id=str(layer.id), name="   ")

        win.canvas_view.command_manager.undo()
        assert layer.name == old_name
        assert win.canvas_view.command_manager.can_undo is False
    finally:
        win._stop_agent_api()


def test_delete_layer_moves_objects_and_is_one_undo_step(
    qtbot: Any, monkeypatch: Any
) -> None:
    """Follows DeleteLayerCommand's existing policy exactly: objects SURVIVE on
    a replacement layer, and layer removal + every reassignment is ONE undo
    step. objects_moved reports the reassignment count."""
    _discard_on_close(monkeypatch)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        scene = win.canvas_scene
        doomed = _add_named_layer(win, "Doomed")
        item = _add_tree(win)
        item.layer_id = doomed.id
        survivor = scene.layers[0]

        result = call_op(win, "delete_layer", layer_id=str(doomed.id))
        assert result["action"] == "delete_layer"
        assert result["item_id"] is None
        assert result["layer_id"] == str(doomed.id)
        assert result["objects_moved"] == 1
        assert scene.get_layer_by_id(doomed.id) is None
        assert item.layer_id == survivor.id  # moved, NOT deleted
        assert scene.find_item_by_id(item.item_id) is not None

        # ONE undo step brings back both the layer and the assignment.
        win.canvas_view.command_manager.undo()
        assert scene.get_layer_by_id(doomed.id) is not None
        assert item.layer_id == doomed.id
        assert win.canvas_view.command_manager.can_undo is False
    finally:
        win._stop_agent_api()


def test_delete_layer_refuses_locked_and_last_layer(
    qtbot: Any, monkeypatch: Any
) -> None:
    """ADR-036 D2.4: a locked layer is the user's 'agent, keep out' signal —
    deleting it would defeat the protection every other refusal relies on.
    And a plan always keeps at least one layer (DeleteLayerCommand needs a
    replacement to exist)."""
    _discard_on_close(monkeypatch)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        scene = win.canvas_scene
        locked = _add_named_layer(win, "Locked", locked=True)
        with pytest.raises(ValueError, match="locked"):
            call_op(win, "delete_layer", layer_id=str(locked.id))
        assert scene.get_layer_by_id(locked.id) is not None

        # Deleting an unlocked layer must not move its objects onto a locked
        # replacement.  The command-level guard protects every caller, not just
        # this Agent API wrapper.
        base = scene.layers[0]
        protected_item = _add_tree(win)
        protected_item.layer_id = base.id
        with pytest.raises(ValueError, match="replacement.*locked"):
            call_op(win, "delete_layer", layer_id=str(base.id))
        assert scene.get_layer_by_id(base.id) is base
        assert protected_item.layer_id == base.id

        # Remove the extra layer by hand so only one remains.
        scene.remove_layer(locked.id)
        assert len(scene.layers) == 1
        with pytest.raises(ValueError, match="only layer"):
            call_op(win, "delete_layer", layer_id=str(scene.layers[0].id))
        assert len(scene.layers) == 1
        assert win.canvas_view.command_manager.can_undo is False
    finally:
        win._stop_agent_api()


def test_gui_delete_layer_refuses_locked_replacement(
    qtbot: Any, monkeypatch: Any
) -> None:
    """The Layers panel path must surface the same protection as the agent."""
    _discard_on_close(monkeypatch)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        scene = win.canvas_scene
        base = scene.layers[0]
        locked = _add_named_layer(win, "Locked replacement", locked=True)
        item = _add_tree(win)
        item.layer_id = base.id

        win._on_layer_deleted(base.id)

        assert scene.layers == [base, locked]
        assert item.layer_id == base.id
        assert win.canvas_view.command_manager.can_undo is False
        assert (
            win.statusBar().currentMessage()
            == "Cannot delete the layer because its replacement layer is locked."
        )

        # The low-level scene path has the same guard and reports no mutation.
        assert scene.remove_layer(base.id) is False
        assert scene.layers == [base, locked]
        assert item.layer_id == base.id
    finally:
        win._stop_agent_api()


def test_set_active_layer_is_session_state_not_an_undo_step(
    qtbot: Any, monkeypatch: Any
) -> None:
    """The active layer is never persisted and never dirties the document; the
    GUI switches it with a bare CanvasScene.set_active_layer (the panel's row
    click), so the agent does too — and the result says plainly there is
    nothing to Ctrl+Z instead of pretending otherwise."""
    _discard_on_close(monkeypatch)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        scene = win.canvas_scene
        other = _add_named_layer(win, "Other")

        result = call_op(win, "set_active_layer", layer_id=str(other.id))
        assert result["action"] == "set_active_layer"
        assert result["item_id"] is None
        assert result["layer_id"] == str(other.id)
        assert "not an undo step" in result["undo_description"]
        assert scene.active_layer.id == other.id
        assert win.canvas_view.command_manager.can_undo is False  # no command pushed

        with pytest.raises(ValueError, match="already the active layer"):
            call_op(win, "set_active_layer", layer_id=str(other.id))
        with pytest.raises(ValueError, match="No layer with id"):
            call_op(win, "set_active_layer", layer_id="bbbb0000-0000-0000-0000-000000000000")
        assert win.canvas_view.command_manager.can_undo is False
    finally:
        win._stop_agent_api()


def test_set_layer_property_visible_hides_objects_and_is_undoable(
    qtbot: Any, monkeypatch: Any
) -> None:
    _discard_on_close(monkeypatch)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        scene = win.canvas_scene
        layer = scene.layers[0]
        item = _add_tree(win)
        item.layer_id = layer.id  # a bare test item has no layer of its own
        scene._update_items_visibility()
        assert item.isVisible()

        result = call_op(win, "set_layer_property", layer_id=str(layer.id), visible=False)
        assert result["action"] == "set_layer_property"
        assert result["layer_id"] == str(layer.id)
        assert layer.visible is False
        assert item.isVisible() is False

        with pytest.raises(ValueError, match="already hidden"):
            call_op(win, "set_layer_property", layer_id=str(layer.id), visible=False)

        win.canvas_view.command_manager.undo()
        assert layer.visible is True
        assert item.isVisible() is True
        assert win.canvas_view.command_manager.can_undo is False
    finally:
        win._stop_agent_api()


def test_set_layer_property_opacity_validates_and_round_trips(
    qtbot: Any, monkeypatch: Any
) -> None:
    _discard_on_close(monkeypatch)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        layer = win.canvas_scene.layers[0]

        result = call_op(win, "set_layer_property", layer_id=str(layer.id), opacity=0.25)
        assert result["action"] == "set_layer_property"
        assert layer.opacity == pytest.approx(0.25)

        for bad in (1.5, -0.1, float("nan")):
            with pytest.raises(ValueError, match="between 0.0 and 1.0"):
                call_op(win, "set_layer_property", layer_id=str(layer.id), opacity=bad)
        with pytest.raises(ValueError, match="already has opacity"):
            call_op(win, "set_layer_property", layer_id=str(layer.id), opacity=0.25)

        win.canvas_view.command_manager.undo()
        assert layer.opacity == pytest.approx(1.0)
        assert win.canvas_view.command_manager.can_undo is False
    finally:
        win._stop_agent_api()


def test_set_layer_property_locks_and_unlocks(qtbot: Any, monkeypatch: Any) -> None:
    """Issue #365 INVERTS the decision #328 made: 'locked' is now agent-writable
    in BOTH directions. The project owner decided agents may lock and unlock
    layers, so this test pins the NEW policy rather than deleting the old one.

    What is deliberately NOT inverted: a locked layer's OBJECTS stay protected.
    The point of this test is that the lock is one ordinary undoable property
    change on the same command the Layers panel uses — not a new write path.
    """
    _discard_on_close(monkeypatch)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        scene = win.canvas_scene
        open_layer = scene.layers[0]
        locked = _add_named_layer(win, "Locked", locked=True)

        # Lock an open layer: one call, one undo step.
        result = call_op(win, "set_layer_property", layer_id=str(open_layer.id), locked=True)
        assert result["action"] == "set_layer_property"
        assert open_layer.locked is True
        cm = win.canvas_view.command_manager
        assert cm.can_undo is True
        cm.undo()
        assert open_layer.locked is False

        # Unlock it again the same way.
        call_op(win, "set_layer_property", layer_id=str(open_layer.id), locked=True)
        call_op(win, "set_layer_property", layer_id=str(open_layer.id), locked=False)
        assert open_layer.locked is False
        # The lock is a real undo step in both directions, not a bare write.
        assert cm.can_undo is True
        cm.undo()
        assert open_layer.locked is True

        # Redundant requests are loud no-ops (one property == one command, and
        # a no-op must not pollute the stack).
        with pytest.raises(ValueError, match="already locked"):
            call_op(win, "set_layer_property", layer_id=str(open_layer.id), locked=True)
        with pytest.raises(ValueError, match="already locked"):
            call_op(win, "set_layer_property", layer_id=str(locked.id), locked=True)
        call_op(win, "set_layer_property", layer_id=str(locked.id), locked=False)
        with pytest.raises(ValueError, match="already unlocked"):
            call_op(win, "set_layer_property", layer_id=str(locked.id), locked=False)
        # Re-lock it: the mixed-property refusal below needs a locked layer.
        call_op(win, "set_layer_property", layer_id=str(locked.id), locked=True)

        # Two properties in one call refuse WITHOUT half-applying either —
        # checked before any command is built.
        with pytest.raises(ValueError, match="exactly ONE"):
            call_op(win, "set_layer_property", layer_id=str(locked.id), visible=False, locked=False)
        assert locked.visible is True
        assert locked.locked is True

        # Display properties of a LOCKED layer stay changeable (the lock
        # protects its objects, not its own display properties — as in the
        # Layers panel, which keeps both controls live on a locked layer).
        shown = call_op(win, "set_layer_property", layer_id=str(locked.id), visible=False)
        assert shown["action"] == "set_layer_property"
        assert locked.visible is False
    finally:
        win._stop_agent_api()


def test_unlock_then_edit_is_a_legitimate_two_call_sequence(
    qtbot: Any, monkeypatch: Any
) -> None:
    """The headline consequence of #365, and the reason the OBJECT-level
    guards were left alone: they test the layer's *current* lock state, so
    "locked" is a real obstacle while the layer is locked, and unlocking is
    what removes it. Two calls, two undo steps, both visible to the user."""
    from open_garden_planner.models.layer import Layer

    _discard_on_close(monkeypatch)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        scene = win.canvas_scene
        locked = Layer(name="Locked", locked=True)
        scene.add_layer(locked)
        item = _add_tree(win)
        item.layer_id = locked.id
        item_id = str(item.item_id)
        start = item.pos()

        # Locked: the move is refused and nothing is undoable.
        with pytest.raises(ValueError, match="locked layer"):
            call_op(win, "move_object", item_id=item_id, dx=40.0, dy=10.0)
        assert item.pos() == start
        assert win.canvas_view.command_manager.can_undo is False

        # Unlock through the agent, then the very same move succeeds.
        call_op(win, "set_layer_property", layer_id=str(locked.id), locked=False)
        result = call_op(win, "move_object", item_id=item_id, dx=40.0, dy=10.0)
        assert result["action"] == "move"
        assert item.pos() == start + QPointF(40.0, 10.0)
    finally:
        win._stop_agent_api()


def test_set_layer_property_requires_exactly_one_property(
    qtbot: Any, monkeypatch: Any
) -> None:
    """One call = one undo step (invariants #4/#13), and one
    SetLayerPropertyCommand carries exactly one property — so two properties
    in one call refuse rather than silently pushing two steps."""
    _discard_on_close(monkeypatch)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        layer_id = str(win.canvas_scene.layers[0].id)
        with pytest.raises(ValueError, match="nothing to change"):
            call_op(win, "set_layer_property", layer_id=layer_id)
        with pytest.raises(ValueError, match="exactly ONE"):
            call_op(win, "set_layer_property", layer_id=layer_id, visible=False, opacity=0.5)
        with pytest.raises(ValueError, match="exactly ONE"):
            call_op(win, "set_layer_property", layer_id=layer_id, visible=False, locked=False)
        assert win.canvas_view.command_manager.can_undo is False
    finally:
        win._stop_agent_api()


def test_layer_ids_round_trip_between_write_and_read_sides(
    qtbot: Any, monkeypatch: Any
) -> None:
    """Acceptance: the ids round-trip — set_object_layer(obj, list_layers()[1].
    layer_id) moves the object and get_object(obj).layer_id matches, through
    the REAL snapshot -> curated-schema path the read tools use."""
    from open_garden_planner.agent_api import queries
    from open_garden_planner.agent_api.mapping import layers_from_snapshot

    _discard_on_close(monkeypatch)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        scene = win.canvas_scene
        created = call_op(win, "create_layer", name="Read Side")
        new_id = created["layer_id"]

        snapshot = call_op(win, "snapshot")
        layers = layers_from_snapshot(snapshot)
        assert [lyr.layer_id for lyr in layers] == [
            str(lyr.id) for lyr in scene.layers
        ]
        target = next(lyr for lyr in layers if lyr.layer_id == new_id)
        assert target.is_active is True
        assert target.name == "Read Side"

        tree = _add_tree(win)
        tree.layer_id = scene.layers[-1].id  # NOT the new layer
        call_op(win, "set_object_layer", item_id=str(tree.item_id), layer_id=target.layer_id)

        snapshot = call_op(win, "snapshot")
        detail = queries.get_object(snapshot, str(tree.item_id))
        assert detail is not None
        assert detail.layer_id == new_id
        assert detail.layer_name == "Read Side"
        refreshed = layers_from_snapshot(snapshot)
        assert next(lyr for lyr in refreshed if lyr.layer_id == new_id).object_count == 1
    finally:
        win._stop_agent_api()


# --- US-D2.6: geometry escape-hatch orchestration --------------------------


def test_set_object_position_shares_move_child_and_reparent_orchestration(
    qtbot: Any, monkeypatch: Any
) -> None:
    """Absolute placement is a delta into the one complete move path."""
    from open_garden_planner.core.object_types import ObjectType
    from open_garden_planner.ui.canvas.items import CircleItem, RectangleItem

    _discard_on_close(monkeypatch)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        scene = win.canvas_scene
        bed = RectangleItem(
            500.0, 500.0, 400.0, 300.0, object_type=ObjectType.RAISED_BED
        )
        plant = CircleItem(
            650.0, 650.0, 30.0, object_type=ObjectType.PERENNIAL
        )
        scene.addItem(bed)
        scene.addItem(plant)
        call_op(win, "set_parent_bed", item_id=str(plant.item_id), bed_id=str(bed.item_id))
        win.canvas_view.command_manager.clear()
        plant_start = plant.scenePos()
        plant_relative = plant.scenePos() - bed.scenePos()

        moved = call_op(win, "set_object_position", item_id=str(bed.item_id), x=800.0, y=700.0)
        assert moved["action"] == "set_position"
        assert moved["children_moved"] == 1
        assert plant.scenePos() - bed.scenePos() == plant_relative
        assert len(win.canvas_view.command_manager._undo_stack) == 1
        win.canvas_view.command_manager.undo()
        assert plant.scenePos() == plant_start

        outside = call_op(
            win, "set_object_position",
            item_id=str(plant.item_id),
            x=1800.0,
            y=1800.0,
        )
        assert outside["bed_membership_changed"] is True
        assert outside["new_parent_bed_id"] is None
        assert plant.parent_bed_id is None
        assert len(win.canvas_view.command_manager._undo_stack) == 1
        win.canvas_view.command_manager.undo()
        assert plant.parent_bed_id == bed.item_id
        assert plant.scenePos() == plant_start

        current_x, current_y = item_center(op_context(win), plant)
        with pytest.raises(ValueError, match="already centred"):
            call_op(
                win, "set_object_position",
                item_id=str(plant.item_id),
                x=current_x,
                y=current_y,
            )
        assert win.canvas_view.command_manager.can_undo is False
    finally:
        win._stop_agent_api()


def test_set_object_position_reaches_read_center_for_rotated_polygon(
    qtbot: Any, monkeypatch: Any
) -> None:
    """The agent's absolute frame must not depend on an object's rotation."""
    from open_garden_planner.core.object_types import ObjectType
    from open_garden_planner.ui.canvas.geometry_apply import apply_rotation
    from open_garden_planner.ui.canvas.items import PolygonItem

    _discard_on_close(monkeypatch)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        polygon = PolygonItem(
            [
                QPointF(100.0, 100.0),
                QPointF(300.0, 120.0),
                QPointF(250.0, 320.0),
            ],
            object_type=ObjectType.GARDEN_BED,
        )
        apply_rotation(polygon, 37.0)
        win.canvas_scene.addItem(polygon)

        result = call_op(win, "set_object_position", item_id=str(polygon.item_id), x=750.0, y=625.0)
        read_x, read_y = item_center(op_context(win), polygon)
        assert result["x"] == read_x
        assert result["y"] == read_y
        assert read_x == pytest.approx(750.0, abs=1e-9)
        assert read_y == pytest.approx(625.0, abs=1e-9)
        assert len(win.canvas_view.command_manager._undo_stack) == 1
    finally:
        win._stop_agent_api()


def test_d26_group_journal_and_lock_protection_is_read_write_asymmetric(
    qtbot: Any, monkeypatch: Any
) -> None:
    """Group members are readable (#825) but get no vertex writes; journal/locked
    objects stay inspectable."""
    from open_garden_planner.core.object_types import ObjectType
    from open_garden_planner.models.layer import Layer
    from open_garden_planner.ui.canvas.items import (
        GroupItem,
        JournalPinItem,
        PolygonItem,
    )

    _discard_on_close(monkeypatch)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        scene = win.canvas_scene
        member = PolygonItem(
            [
                QPointF(100.0, 100.0),
                QPointF(200.0, 100.0),
                QPointF(150.0, 200.0),
            ]
        )
        group = GroupItem()
        scene.addItem(member)
        scene.addItem(group)
        group.addToGroup(member)
        # A member can be read (#825); the drill-down offers no vertex editing, so the
        # vertex writes still refuse it (a member's move is tested in
        # test_group_member_agent_tools).
        assert call_op(win, "get_geometry", item_id=str(member.item_id))["item_id"] == str(
            member.item_id)
        with pytest.raises(ValueError, match="member of a group"):
            call_op(win, "set_vertex", item_id=str(member.item_id), index=0, x=120.0, y=120.0)

        pin = JournalPinItem(300.0, 300.0, "note-1")
        scene.addItem(pin)
        assert call_op(win, "get_geometry", item_id=str(pin.item_id))["type"] == "journal_pin"
        # (a pin may be placed by set_object_position since #820: see the move test above)
        with pytest.raises(ValueError, match="journal pin"):
            call_op(win, "add_vertex", item_id=str(pin.item_id), index=0, x=400.0, y=400.0)

        locked_layer = Layer(name="Locked D2.6", locked=True)
        scene.add_layer(locked_layer)
        locked = PolygonItem(
            [
                QPointF(500.0, 500.0),
                QPointF(650.0, 500.0),
                QPointF(600.0, 650.0),
            ],
            object_type=ObjectType.GARDEN_BED,
            layer_id=locked_layer.id,
        )
        scene.addItem(locked)
        assert call_op(win, "get_geometry", item_id=str(locked.item_id))["item_id"] == str(
            locked.item_id
        )
        refusals = (
            lambda: call_op(
                win, "set_object_position",
                item_id=str(locked.item_id),
                x=800.0,
                y=800.0,
            ),
            lambda: call_op(
                win, "set_vertex",
                item_id=str(locked.item_id),
                index=0,
                x=510.0,
                y=510.0,
            ),
            lambda: call_op(
                win, "add_vertex",
                item_id=str(locked.item_id),
                index=1,
                x=700.0,
                y=700.0,
            ),
            lambda: call_op(win, "delete_vertex", item_id=str(locked.item_id), index=0),
        )
        for refusal in refusals:
            with pytest.raises(ValueError, match="locked layer"):
                refusal()

        triangle = PolygonItem(
            [
                QPointF(900.0, 500.0),
                QPointF(1050.0, 500.0),
                QPointF(980.0, 650.0),
            ],
            object_type=ObjectType.GARDEN_BED,
        )
        scene.addItem(triangle)
        with pytest.raises(ValueError, match="at least 3"):
            call_op(win, "delete_vertex", item_id=str(triangle.item_id), index=0)
        assert triangle._get_vertex_count() == 3
        assert win.canvas_view.command_manager.can_undo is False
        assert win._project_manager.is_dirty is False
    finally:
        win._stop_agent_api()


def test_vertex_tools_refuse_rect_backed_items(qtbot: Any, monkeypatch: Any) -> None:
    """The capability predicate and its error must agree for non-vertex shapes."""
    from open_garden_planner.core.object_types import ObjectType
    from open_garden_planner.ui.canvas.items import RectangleItem

    _discard_on_close(monkeypatch)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        rectangle = RectangleItem(
            500.0, 500.0, 120.0, 80.0, object_type=ObjectType.GARDEN_BED
        )
        win.canvas_scene.addItem(rectangle)
        geometry = call_op(win, "get_geometry", item_id=str(rectangle.item_id))
        assert geometry["vertex_editable"] is False
        assert geometry["width_cm"] == 120.0

        for call in (
            lambda: call_op(
                win, "set_vertex",
                item_id=str(rectangle.item_id),
                index=0,
                x=510.0,
                y=510.0,
            ),
            lambda: call_op(
                win, "add_vertex",
                item_id=str(rectangle.item_id),
                index=0,
                x=600.0,
                y=600.0,
            ),
            lambda: call_op(win, "delete_vertex", item_id=str(rectangle.item_id), index=0),
        ):
            with pytest.raises(ValueError, match="not a vertex-backed shape"):
                call()
        assert win.canvas_view.command_manager.can_undo is False
        assert win._project_manager.is_dirty is False
    finally:
        win._stop_agent_api()


def test_house_vertex_topology_recomputes_linked_ridge_and_undoes_cleanly(
    qtbot: Any, monkeypatch: Any
) -> None:
    """US-D2.6 preserves the existing HOUSE/ridge invariant on add/delete.

    Since #364 the sync *recomputes* the ridge from the polygon rather than
    re-projecting its existing endpoints, so this still asserts "attached to
    the boundary" but the mechanism is now a pure function of the polygon.
    """
    import copy

    from open_garden_planner.core.object_types import ObjectType
    from open_garden_planner.ui.canvas.items import PolygonItem, PolylineItem
    from open_garden_planner.ui.canvas.items.polygon_item import (
        _project_to_polygon_boundary,
    )

    def ridge_is_attached() -> bool:
        return all(
            _project_to_polygon_boundary(
                house.polygon(), house.mapFromScene(ridge.mapToScene(point))
            )
            == house.mapFromScene(ridge.mapToScene(point))
            for point in ridge.points
        )

    _discard_on_close(monkeypatch)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        scene = win.canvas_scene
        house = PolygonItem(
            [
                QPointF(0.0, 0.0),
                QPointF(200.0, 0.0),
                QPointF(200.0, 150.0),
                QPointF(0.0, 150.0),
            ],
            object_type=ObjectType.HOUSE,
        )
        ridge = PolylineItem(
            [QPointF(100.0, 0.0), QPointF(100.0, 150.0)],
            object_type=ObjectType.ROOF_RIDGE,
        )
        house.set_metadata("ridge_item_id", str(ridge.item_id))
        scene.addItem(house)
        scene.addItem(ridge)
        house_baseline = copy.deepcopy(win._project_manager._serialize_item(house))
        ridge_baseline = copy.deepcopy(win._project_manager._serialize_item(ridge))

        added = call_op(win, "add_vertex", item_id=str(house.item_id), index=3, x=100.0, y=220.0)
        assert added["vertex_count"] == 5
        ridge_top = ridge.mapToScene(ridge._points[-1])
        # The old endpoint is now interior, so the ridge is recomputed onto the
        # enlarged outline rather than merely stretched to an arbitrary point.
        assert ridge_top.y() > 150.0
        assert win._project_manager._serialize_item(ridge) != ridge_baseline
        assert ridge_is_attached()
        assert len(win.canvas_view.command_manager._undo_stack) == 1
        win.canvas_view.command_manager.undo()
        assert win._project_manager._serialize_item(house) == house_baseline
        assert ridge_is_attached()

        deleted = call_op(win, "delete_vertex", item_id=str(house.item_id), index=3)
        assert deleted["vertex_count"] == 3
        assert ridge_is_attached()
        assert len(win.canvas_view.command_manager._undo_stack) == 1
        win.canvas_view.command_manager.undo()
        assert win._project_manager._serialize_item(house) == house_baseline
        assert ridge_is_attached()
        assert win.canvas_view.command_manager.can_undo is False
    finally:
        win._stop_agent_api()


def test_get_geometry_refuses_duplicate_live_ids_without_dirtying(
    qtbot: Any, monkeypatch: Any
) -> None:
    """A stable read must not choose an arbitrary live wrapper for a duplicate UUID."""
    from open_garden_planner.ui.canvas.items import CalloutItem

    _discard_on_close(monkeypatch)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        first = CalloutItem(QPointF(100.0, 100.0), QPointF(30.0, 30.0), "first")
        duplicate = CalloutItem(
            QPointF(200.0, 200.0), QPointF(30.0, 30.0), "duplicate"
        )
        duplicate._item_id = first.item_id
        win.canvas_scene.addItem(first)
        win.canvas_scene.addItem(duplicate)

        with pytest.raises(ValueError, match="duplicate live UUIDs"):
            call_op(win, "get_geometry", item_id=str(first.item_id))
        assert win.canvas_view.command_manager.can_undo is False
        assert win._project_manager.is_dirty is False
    finally:
        win._stop_agent_api()


# ---------------------------------------------------------------------------
# Issue #365: document lifecycle - new_plan / open_plan
#
# Both REPLACE the open document, so both are token-gated (asserted by the
# WRITE_TOOL_NAMES drift guard in tests/unit/test_agent_api_auth.py) and both
# carry the unsaved-changes guard. Neither is an undo step: a new/loaded
# document resets the stack, so there is nothing to Ctrl+Z back to.
# ---------------------------------------------------------------------------


def test_new_plan_refuses_a_dirty_plan_and_force_replaces_it(
    qtbot: Any, monkeypatch: Any
) -> None:
    """The unsaved-changes guard. The GUI asks the user at this point; an
    agent cannot raise a prompt, so the choice is binary -- refuse, or proceed
    when the caller says force=true. Refusing must leave the plan untouched."""
    _discard_on_close(monkeypatch)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        # An agent write, not a raw scene add: only a command emits
        # stack_changed -> mark_dirty, which is what is_dirty reflects.
        call_op(
            win, "create_object",
            object_type="TREE",
            x=10.0,
            y=10.0,
            width=None,
            height=None,
            radius=None,
            name=None,
            species=None,
        )
        assert win._project_manager.is_dirty is True
        before = len(win.canvas_scene.items())

        with pytest.raises(ValueError, match="unsaved changes"):
            call_op(win, "new_plan", width_cm=None, height_cm=None, force=False)
        # Refused means the document is still there, not half-cleared.
        assert len(win.canvas_scene.items()) == before

        result = call_op(win, "new_plan", width_cm=None, height_cm=None, force=True)
        assert result["width_cm"] == pytest.approx(win.canvas_scene.width_cm)
        assert len(win.canvas_scene.items()) == 0
        # A fresh document is clean and has no undo history.
        assert win._project_manager.is_dirty is False
        assert win.canvas_view.command_manager.can_undo is False
    finally:
        win._stop_agent_api()


def test_new_plan_uses_given_dimensions_and_defaults_to_current(
    qtbot: Any, monkeypatch: Any
) -> None:
    """Omitting a dimension keeps the current canvas, so a clean slate is the
    size the user was already working at (the GUI dialog's pre-filled value)."""
    _discard_on_close(monkeypatch)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        call_op(win, "new_plan", width_cm=1000.0, height_cm=700.0, force=True)
        assert win.canvas_scene.width_cm == pytest.approx(1000.0)
        assert win.canvas_scene.height_cm == pytest.approx(700.0)

        # Omitting both now keeps 1000x700, NOT some other default.
        call_op(win, "new_plan", width_cm=None, height_cm=None, force=True)
        assert win.canvas_scene.width_cm == pytest.approx(1000.0)
        assert win.canvas_scene.height_cm == pytest.approx(700.0)
    finally:
        win._stop_agent_api()


def test_new_plan_refuses_an_absurd_canvas(qtbot: Any, monkeypatch: Any) -> None:
    """Refused rather than clamped -- a clamped canvas is a silently
    different plan than the agent asked for."""
    _discard_on_close(monkeypatch)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        before_w = win.canvas_scene.width_cm
        before_h = win.canvas_scene.height_cm
        with pytest.raises(ValueError, match="width_cm"):
            call_op(win, "new_plan", width_cm=1e9, height_cm=None, force=True)
        assert win.canvas_scene.width_cm == pytest.approx(before_w)
        assert win.canvas_scene.height_cm == pytest.approx(before_h)
    finally:
        win._stop_agent_api()


def test_open_plan_round_trips_through_save(
    qtbot: Any, monkeypatch: Any, tmp_path: Path
) -> None:
    """The round trip #365 exists for: create -> save -> new_plan -> open_plan
    restores the objects. Before this, the only way to verify an agent's own
    work was to fall back on the GUI."""
    _discard_on_close(monkeypatch)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        call_op(win, "new_plan", width_cm=900.0, height_cm=700.0, force=True)
        _add_tree(win)
        assert len(win.canvas_scene.items()) == 1

        target = tmp_path / "round-trip.ogp"
        from open_garden_planner.agent_api.exports import save_plan_file

        save_plan_file(
            win.canvas_scene, win._project_manager, win._soil_service, str(target)
        )
        assert target.exists()

        # Wipe it, then load it back through the agent's own tool.
        call_op(win, "new_plan", width_cm=900.0, height_cm=700.0, force=True)
        assert len(win.canvas_scene.items()) == 0

        result = call_op(win, "open_plan", file_path=str(target), force=True)
        assert result["file_path"] == str(target)
        assert len(win.canvas_scene.items()) == 1
        assert win.canvas_scene.width_cm == pytest.approx(900.0)
    finally:
        win._stop_agent_api()


def test_open_plan_refuses_a_dirty_plan(
    qtbot: Any, monkeypatch: Any, tmp_path: Path
) -> None:
    _discard_on_close(monkeypatch)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        call_op(win, "new_plan", width_cm=900.0, height_cm=700.0, force=True)
        call_op(
            win, "create_object",
            object_type="TREE",
            x=10.0,
            y=10.0,
            width=None,
            height=None,
            radius=None,
            name=None,
            species=None,
        )
        assert win._project_manager.is_dirty is True
        before = len(win.canvas_scene.items())

        with pytest.raises(ValueError, match="unsaved changes"):
            call_op(win, "open_plan", file_path=str(tmp_path / "other.ogp"), force=False)
        assert len(win.canvas_scene.items()) == before
    finally:
        win._stop_agent_api()


def test_open_plan_refusals_leave_the_document_intact(
    qtbot: Any, monkeypatch: Any, tmp_path: Path
) -> None:
    """Every refusal path: a missing file, a non-.ogp file, and a corrupt one.

    The corrupt case is the interesting one: the GUI's own open path reports a
    parse failure in a MODAL QMessageBox, which an agent must never raise on
    its behalf -- so the agent's path must surface an exception instead.
    """
    _discard_on_close(monkeypatch)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        call_op(win, "new_plan", width_cm=900.0, height_cm=700.0, force=True)
        _add_tree(win)
        before = len(win.canvas_scene.items())

        with pytest.raises(ValueError, match="No such plan file"):
            call_op(win, "open_plan", file_path=str(tmp_path / "missing.ogp"), force=True)
        assert len(win.canvas_scene.items()) == before

        wrong_suffix = tmp_path / "plan.txt"
        wrong_suffix.write_text("{}", encoding="utf-8")
        with pytest.raises(ValueError, match=r"\.ogp"):
            call_op(win, "open_plan", file_path=str(wrong_suffix), force=True)
        assert len(win.canvas_scene.items()) == before

        corrupt = tmp_path / "corrupt.ogp"
        corrupt.write_text("{not json at all", encoding="utf-8")
        # Narrow, not `Exception`: a broad catch also passes on an unrelated
        # AttributeError, which is how a "the refusal works" test can be green
        # for the wrong reason.
        with pytest.raises((json.JSONDecodeError, ValueError, KeyError, TypeError)):
            call_op(win, "open_plan", file_path=str(corrupt), force=True)
    finally:
        win._stop_agent_api()
