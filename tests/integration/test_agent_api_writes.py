"""End-to-end integration tests for the Agent API write tools (US-D2.0–D2.6).

Boots ``AgentApiServer`` in-process with writes enabled + a token, against a
real ``CanvasView`` (so its ``command_manager`` and scene are the same ones the
GUI uses), then drives it with the real MCP streamable-HTTP client from a worker
thread while the main thread pumps the Qt event loop. This pins the D2 contract:

  * an unauthenticated write call is rejected and the scene is unchanged;
  * authenticated create/move/delete, absolute positioning, live geometry reads,
    vertex writes, global ``undo``/``redo``, and callout hardening mutate or
    refuse through the real transport;
  * each document mutation follows the GUI command path (Ctrl+Z reverses it)
    and marks the document dirty (invariants #3/#4/#13);
  * same-scene load cleanup, concurrent deletes, and bounded callout offsets
    leave the scene/history in a truthful state.

It also carries a TOOL-LEVEL contract test for issue #365's ``new_plan`` /
``open_plan``, which exists because of a real bug: both returned
``ExportResult(**result)`` while their providers returned a dict with no
``format`` (and a ``None`` ``file_path`` against a ``str`` field), so BOTH
raised a pydantic ``ValidationError`` on every *successful* call over the wire
while every test that called the main-thread body directly stayed green. The
gap was the two lines between the provider and the tool. A tool whose result
crosses a BaseModel is a contract, and only the transport exercises it.
"""

from __future__ import annotations

import asyncio
import json
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from PyQt6.QtCore import QPointF
from PyQt6.QtWidgets import QMessageBox

from open_garden_planner.agent_api import (
    AgentApiServer,
)
from open_garden_planner.app.application import GardenPlannerApp
from open_garden_planner.app.settings import get_settings
from open_garden_planner.core import ProjectManager
from open_garden_planner.core.commands import CreateItemCommand
from open_garden_planner.core.item_geometry import scene_frame_rect
from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.ui.canvas.canvas_view import CanvasView
from open_garden_planner.ui.canvas.items import (
    ArcItem,
    BezierItem,
    CalloutItem,
    CircleItem,
    PolygonItem,
    PolylineItem,
    RectangleItem,
)
from tests.agent_api_helpers import start_server

TOKEN = "test-write-token-12345"

_APP_BY_VIEW: dict[int, GardenPlannerApp] = {}


@pytest.fixture()
def canvas(qtbot: Any, monkeypatch: pytest.MonkeyPatch) -> Any:
    """Use a real ``GardenPlannerApp`` so providers are production-wired."""
    get_settings().show_welcome_on_startup = False
    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *_args, **_kwargs: QMessageBox.StandardButton.Discard,
    )
    app = GardenPlannerApp()
    qtbot.addWidget(app)
    view = app.canvas_view
    view.set_snap_enabled(False)
    _APP_BY_VIEW[id(view)] = app
    try:
        yield view
    finally:
        _APP_BY_VIEW.pop(id(view), None)
        app._stop_agent_api()


def _providers(view: CanvasView) -> Any:
    """Return the exact provider graph the production app gives its server."""
    app = _APP_BY_VIEW.get(id(view))
    if app is None:
        raise AssertionError("canvas fixture did not register its GardenPlannerApp")
    return app._agent_host.build_dispatcher()


def _drive(server: AgentApiServer, body: Callable[[Any], Any], result: dict[str, Any]) -> None:
    async def run() -> None:
        from mcp import ClientSession

        # Use streamablehttp_client specifically: it accepts a `headers` kwarg
        # (the other streamable_http_client overload does not) — required to
        # send the Authorization: Bearer token these write tests exercise.
        from mcp.client.streamable_http import streamablehttp_client as http_client

        await body((http_client, ClientSession, server.url))

    try:
        asyncio.run(run())
    except Exception as exc:
        result["error"] = exc
    finally:
        result["done"] = True


def _run(server: AgentApiServer, body: Callable[[Any], Any], qtbot: Any) -> dict[str, Any]:
    result: dict[str, Any] = {}
    threading.Thread(
        target=_drive, args=(server, body, result), name="mcp-write-test-client"
    ).start()
    qtbot.waitUntil(lambda: result.get("done", False), timeout=20000)
    assert result.get("error") is None, result.get("error")
    return result


def test_create_object_end_to_end(canvas: Any, qtbot: Any) -> None:
    """US-D2.1: an authenticated create_object call reaches the scene over the
    real MCP transport and is one undoable step."""
    from uuid import UUID

    view = canvas
    scene = view.scene()
    before = len(scene.items())

    server, _ = start_server(_providers(view), write_token=TOKEN, writes_enabled=True)

    async def body(ctx: Any) -> None:
        http_client, ClientSession, url = ctx
        headers = {"Authorization": f"Bearer {TOKEN}"}
        async with (
            http_client(url, headers=headers) as (r, w, _),
            ClientSession(r, w) as session,
        ):
            await session.initialize()
            call = await session.call_tool(
                "create_object",
                {"object_type": "TREE", "x": 800.0, "y": 600.0, "radius": 45.0},
            )
            body.result = call.structuredContent  # type: ignore[attr-defined]

    try:
        _run(server, body, qtbot)
    finally:
        server.stop()

    created = body.result  # type: ignore[attr-defined]
    assert created["action"] == "create"
    assert len(scene.items()) > before
    item = scene.find_item_by_id(UUID(created["item_id"]))
    assert item is not None

    # One undoable step that reverses cleanly.
    assert view.command_manager.can_undo
    view.command_manager.undo()
    assert scene.find_item_by_id(UUID(created["item_id"])) is None


def test_create_object_shape_families_end_to_end(
    canvas: Any, qtbot: Any, tmp_path: Path
) -> None:
    """US-D2.5: every discovered creatable type crosses the real MCP transport.

    The provider uses the same loader factory as the application-side
    orchestration; this test additionally proves the expanded parameter names
    survive MCP schema generation, auth, marshaling and result decoding.  The
    resulting plan is then saved and loaded again, so the discovery roster is
    also a round-trip contract rather than merely a construction roster.
    """
    from open_garden_planner.agent_api.creates import (
        _CIRCLE_TYPE_NAMES,
        _ELLIPSE_TYPE_NAMES,
        _POLYGON_TYPE_NAMES,
        _POLYLINE_TYPE_NAMES,
        _RECT_TYPE_NAMES,
        CREATABLE_TYPE_NAMES,
    )
    from open_garden_planner.ui.canvas.canvas_scene import CanvasScene

    view = canvas
    scene = view.scene()
    before = len([item for item in scene.items() if item.parentItem() is None])
    server, _ = start_server(_providers(view), write_token=TOKEN, writes_enabled=True)

    def request_for(object_type: str, index: int) -> dict[str, Any]:
        """Build a small, in-bounds request for each discovered family member."""
        x = 250.0 + (index % 10) * 450.0
        y = 250.0 + (index // 10) * 550.0
        if object_type in _CIRCLE_TYPE_NAMES:
            return {"object_type": object_type, "x": x, "y": y, "radius": 30.0}
        if object_type in _RECT_TYPE_NAMES:
            return {
                "object_type": object_type,
                "x": x,
                "y": y,
                "width": 120.0,
                "height": 80.0,
            }
        if object_type in _ELLIPSE_TYPE_NAMES:
            return {
                "object_type": object_type,
                "x": x,
                "y": y,
                "width": 120.0,
                "height": 80.0,
            }
        if object_type in _POLYGON_TYPE_NAMES:
            return {
                "object_type": object_type,
                "points": [
                    [x - 60.0, y - 40.0],
                    [x + 60.0, y - 40.0],
                    [x + 60.0, y + 40.0],
                    [x - 60.0, y + 40.0],
                ],
            }
        if object_type in _POLYLINE_TYPE_NAMES:
            return {
                "object_type": object_type,
                "points": [[x - 60.0, y - 30.0], [x + 60.0, y + 30.0]],
            }
        return {"object_type": object_type, "x": x, "y": y, "text": "Inspect this area"}

    requests = [
        request_for(object_type, index)
        for index, object_type in enumerate(sorted(CREATABLE_TYPE_NAMES))
    ]

    async def body(ctx: Any) -> None:
        http_client, ClientSession, url = ctx
        headers = {"Authorization": f"Bearer {TOKEN}"}
        async with (
            http_client(url, headers=headers) as (r, w, _),
            ClientSession(r, w) as session,
        ):
            await session.initialize()
            catalog = await session.call_tool("list_creatable_types", {})
            body.results = [
                (await session.call_tool("create_object", request)).structuredContent
                for request in requests
            ]  # type: ignore[attr-defined]
            body.catalog = catalog.structuredContent["result"]  # type: ignore[attr-defined]

    try:
        _run(server, body, qtbot)
    finally:
        server.stop()

    results = body.results  # type: ignore[attr-defined]
    catalog = body.catalog  # type: ignore[attr-defined]
    assert {entry["object_type"] for entry in catalog if entry["creatable"]} == {
        request["object_type"] for request in requests
    }
    assert all(result["action"] == "create" for result in results)
    house_result = next(
        result
        for request, result in zip(requests, results, strict=True)
        if request["object_type"] == "HOUSE"
    )
    assert sum(result["linked_items_created"] for result in results) == 4
    # Every ridge-bearing building gets a linked ROOF_RIDGE: HOUSE, GARAGE_SHED,
    # TOOL_SHED and GREENHOUSE (#768, #1318).
    for kind in ("HOUSE", "GARAGE_SHED", "TOOL_SHED", "GREENHOUSE"):
        result = next(
            result
            for request, result in zip(requests, results, strict=True)
            if request["object_type"] == kind
        )
        assert result["linked_items_created"] == 1
    top_level = [item for item in scene.items() if item.parentItem() is None]
    assert len(top_level) == before + len(requests) + 4  # four ridges

    manager = ProjectManager()
    save_path = tmp_path / "agent-created-shapes.ogp"
    manager.save(scene, save_path)
    loaded = CanvasScene(width_cm=scene.width_cm, height_cm=scene.height_cm)
    manager.load(loaded, save_path)
    loaded_items = [
        item
        for item in loaded.items()
        if item.parentItem() is None and getattr(item, "object_type", None) is not None
    ]
    loaded_types = {item.object_type.name for item in loaded_items}
    assert {request["object_type"] for request in requests} <= loaded_types
    loaded_ids = {str(item.item_id) for item in loaded_items}
    assert {result["item_id"] for result in results} <= loaded_ids
    house = loaded.find_item_by_id(UUID(house_result["item_id"]))
    assert house is not None
    assert house.metadata.get("ridge_item_id")

    # Every create call produces one undo entry; the HOUSE entry removes
    # both the house and its ridge, proving the composite remains one step.
    for _ in requests:
        view.command_manager.undo()
    assert len([item for item in scene.items() if item.parentItem() is None]) == before


def test_reload_layer_counts_match_objects_after_document_round_trip(
    canvas: Any, qtbot: Any, tmp_path: Path
) -> None:
    """#353: same-scene load must not leave duplicate serialized objects.

    The old load cleanup tuple omitted callouts and the two non-GardenItemMixin
    curve classes.  A second load therefore left one stale top-level object per
    omitted class, which inflated ``list_layers.object_count`` while the
    curated object list still exposed the new instances.  Exercise the real MCP
    read tools after the second load, not only ``ProjectManager`` internals.
    """
    view = canvas
    scene = view.scene()
    app = _APP_BY_VIEW[id(view)]
    manager = app._project_manager

    layer_id = scene.active_layer.id
    callout = CalloutItem(
        QPointF(120.0, 140.0),
        QPointF(80.0, -60.0),
        "Inspect bed",
        layer_id=layer_id,
    )
    arc = ArcItem(
        QPointF(350.0, 180.0),
        80.0,
        20.0,
        120.0,
        name="Arc",
        layer_id=layer_id,
    )
    bezier = BezierItem(
        [QPointF(500.0, 120.0), QPointF(580.0, 220.0)],
        [QPointF(480.0, 150.0), QPointF(550.0, 180.0)],
        [QPointF(520.0, 90.0), QPointF(610.0, 250.0)],
        name="Bezier",
        layer_id=layer_id,
    )
    for item in (callout, arc, bezier):
        scene.addItem(item)

    save_path = tmp_path / "round-trip-counts.ogp"
    manager.save(scene, save_path)
    # Deliberately load into the *same* scene.  This is the lifecycle that
    # exposed the duplicate-id and false-success findings in issue #353.
    manager.load(scene, save_path)

    assert len([item for item in scene.items() if isinstance(item, CalloutItem)]) == 1
    assert len([item for item in scene.items() if isinstance(item, ArcItem)]) == 1
    assert len([item for item in scene.items() if isinstance(item, BezierItem)]) == 1

    server, _ = start_server(_providers(view), write_token=TOKEN, writes_enabled=True)

    async def body(ctx: Any) -> None:
        http_client, ClientSession, url = ctx
        headers = {"Authorization": f"Bearer {TOKEN}"}
        async with (
            http_client(url, headers=headers) as (r, w, _),
            ClientSession(r, w) as session,
        ):
            await session.initialize()
            layers = await session.call_tool("list_layers", {})
            objects = await session.call_tool("list_objects", {})
            body.layers = layers.structuredContent["result"]  # type: ignore[attr-defined]
            body.objects = objects.structuredContent["result"]  # type: ignore[attr-defined]

    try:
        _run(server, body, qtbot)
    finally:
        server.stop()

    objects_by_layer: dict[str, list[dict[str, Any]]] = {}
    for obj in body.objects:  # type: ignore[attr-defined]
        layer_id = obj.get("layer_id")
        if layer_id:
            objects_by_layer.setdefault(str(layer_id), []).append(obj)
    for layer in body.layers:  # type: ignore[attr-defined]
        layer_id = str(layer["layer_id"])
        assert layer["object_count"] == len(objects_by_layer.get(layer_id, []))


def test_unauthenticated_create_is_rejected(canvas: Any, qtbot: Any) -> None:
    """The write gate covers create_object too, not just move/delete."""
    view = canvas
    scene = view.scene()
    before = len(scene.items())

    server, _ = start_server(_providers(view), write_token=TOKEN, writes_enabled=True)

    async def body(ctx: Any) -> None:
        http_client, ClientSession, url = ctx
        async with (
            http_client(url) as (r, w, _),
            ClientSession(r, w) as session,
        ):
            await session.initialize()
            call = await session.call_tool(
                "create_object",
                {"object_type": "TREE", "x": 800.0, "y": 600.0, "radius": 45.0},
            )
            body.is_error = call.isError  # type: ignore[attr-defined]

    try:
        _run(server, body, qtbot)
    finally:
        server.stop()

    assert body.is_error is True  # type: ignore[attr-defined]
    # Nothing was created and nothing is undoable.
    assert len(scene.items()) == before
    assert view.command_manager.can_undo is False


def test_move_object_end_to_end(canvas: Any, qtbot: Any) -> None:
    view = canvas
    scene = view.scene()
    circle = CircleItem(200, 200, 30, object_type=ObjectType.TREE)
    scene.addItem(circle)
    item_id = str(circle.item_id)
    start = circle.sceneBoundingRect().center()

    server, _ = start_server(_providers(view), write_token=TOKEN, writes_enabled=True)

    async def body(ctx: Any) -> None:
        http_client, ClientSession, url = ctx
        headers = {"Authorization": f"Bearer {TOKEN}"}
        async with (
            http_client(url, headers=headers) as (r, w, _),
            ClientSession(r, w) as session,
        ):
            await session.initialize()
            call = await session.call_tool(
                "move_object", {"item_id": item_id, "dx": 50.0, "dy": -25.0}
            )
            body.result = call.structuredContent  # type: ignore[attr-defined]

    try:
        _run(server, body, qtbot)
    finally:
        server.stop()

    moved = circle.sceneBoundingRect().center()
    assert moved.x() == start.x() + 50.0
    assert moved.y() == start.y() - 25.0
    # One undoable step that reverses cleanly.
    assert view.command_manager.can_undo
    view.command_manager.undo()
    back = circle.sceneBoundingRect().center()
    assert back.x() == start.x()
    assert back.y() == start.y()


def test_move_object_refuses_a_lone_group_member_without_a_side_effect(
    canvas: Any, qtbot: Any
) -> None:
    """#1020: a grouped child is not addressable, and a refused move changes nothing.

    The curated read tools never expose a member's id, and the write guard keeps
    that promise for a rotated (and scaled) group too — the transform is not an
    escape hatch. The scene delta inside such a group is fixed where it lives,
    ``MoveItemsCommand(delta_frame="scene")``; the test above pins it.
    """
    from open_garden_planner.core.commands import GroupCommand
    from open_garden_planner.ui.canvas.items.group_item import GroupItem

    view = canvas
    scene = view.scene()
    bed = RectangleItem(400.0, 300.0, 300.0, 200.0, object_type=ObjectType.RAISED_BED)
    plant = CircleItem(470.0, 380.0, 15.0, object_type=ObjectType.PERENNIAL)
    scene.addItem(bed)
    scene.addItem(plant)
    view.command_manager.execute(GroupCommand(scene, [bed, plant]))
    group = next(item for item in scene.items() if isinstance(item, GroupItem))
    group.setRotation(30.0)
    group.setScale(1.5)
    scene.clearSelection()
    start = QPointF(plant.scenePos())
    undo_before = view.command_manager.undo_depth
    items_before = len(scene.items())
    item_id = str(plant.item_id)

    server, _ = start_server(_providers(view), write_token=TOKEN, writes_enabled=True)

    async def body(ctx: Any) -> None:
        http_client, ClientSession, url = ctx
        headers = {"Authorization": f"Bearer {TOKEN}"}
        async with (
            http_client(url, headers=headers) as (r, w, _),
            ClientSession(r, w) as session,
        ):
            await session.initialize()
            call = await session.call_tool(
                "move_object", {"item_id": item_id, "dx": 37.5, "dy": -19.25}
            )
            body.text = call.content[0].text  # type: ignore[attr-defined]
            body.is_error = call.isError  # type: ignore[attr-defined]

    try:
        _run(server, body, qtbot)
    finally:
        server.stop()

    assert body.is_error is True  # type: ignore[attr-defined]
    assert "member of a group" in body.text  # type: ignore[attr-defined]
    assert plant.scenePos() == start
    assert len(scene.items()) == items_before
    assert view.command_manager.undo_depth == undo_before, "a refusal is not an undo step"


def test_move_object_authenticated_via_query_param(canvas: Any, qtbot: Any) -> None:
    """The ``?token=`` URL route with NO Authorization header — Claude Code does
    not transmit configured headers on tool-call requests (anthropics/claude-code
    #50464), so the token rides the URL, which every client always sends."""
    view = canvas
    scene = view.scene()
    circle = CircleItem(200, 200, 30, object_type=ObjectType.TREE)
    scene.addItem(circle)
    item_id = str(circle.item_id)
    start = circle.sceneBoundingRect().center()

    server, _ = start_server(_providers(view), write_token=TOKEN, writes_enabled=True)

    async def body(ctx: Any) -> None:
        http_client, ClientSession, url = ctx
        # Token in the URL query string; no headers kwarg at all.
        async with (
            http_client(f"{url}?token={TOKEN}") as (r, w, _),
            ClientSession(r, w) as session,
        ):
            await session.initialize()
            await session.call_tool(
                "move_object", {"item_id": item_id, "dx": 50.0, "dy": -25.0}
            )

    try:
        _run(server, body, qtbot)
    finally:
        server.stop()

    moved = circle.sceneBoundingRect().center()
    assert moved.x() == start.x() + 50.0
    assert moved.y() == start.y() - 25.0
    assert view.command_manager.can_undo
    view.command_manager.undo()
    back = circle.sceneBoundingRect().center()
    assert back.x() == start.x()
    assert back.y() == start.y()


def test_delete_object_end_to_end(canvas: Any, qtbot: Any) -> None:
    view = canvas
    scene = view.scene()
    circle = CircleItem(200, 200, 30, object_type=ObjectType.TREE)
    scene.addItem(circle)
    item_id = str(circle.item_id)

    server, _ = start_server(_providers(view), write_token=TOKEN, writes_enabled=True)

    async def body(ctx: Any) -> None:
        http_client, ClientSession, url = ctx
        headers = {"Authorization": f"Bearer {TOKEN}"}
        async with (
            http_client(url, headers=headers) as (r, w, _),
            ClientSession(r, w) as session,
        ):
            await session.initialize()
            await session.call_tool("delete_object", {"item_id": item_id})

    try:
        _run(server, body, qtbot)
    finally:
        server.stop()

    assert scene.find_item_by_id(circle.item_id) is None
    # Undo restores the object.
    assert view.command_manager.can_undo
    view.command_manager.undo()
    assert scene.find_item_by_id(circle.item_id) is not None


def test_delete_object_refuses_duplicate_id_without_false_success(
    canvas: Any, qtbot: Any
) -> None:
    """#353: a stale same-id callout must never be reported as deleted."""
    view = canvas
    scene = view.scene()
    first = CalloutItem(QPointF(100.0, 100.0), QPointF(20.0, 20.0), "first")
    duplicate = CalloutItem(QPointF(200.0, 200.0), QPointF(20.0, 20.0), "duplicate")
    duplicate._item_id = first.item_id
    scene.addItem(first)
    scene.addItem(duplicate)
    item_id = str(first.item_id)

    server, _ = start_server(_providers(view), write_token=TOKEN, writes_enabled=True)

    async def body(ctx: Any) -> None:
        http_client, ClientSession, url = ctx
        headers = {"Authorization": f"Bearer {TOKEN}"}
        async with (
            http_client(url, headers=headers) as (r, w, _),
            ClientSession(r, w) as session,
        ):
            await session.initialize()
            call = await session.call_tool("delete_object", {"item_id": item_id})
            body.is_error = call.isError  # type: ignore[attr-defined]

    try:
        _run(server, body, qtbot)
    finally:
        server.stop()

    assert body.is_error is True  # type: ignore[attr-defined]
    assert sum(
        1
        for item in scene.items()
        if isinstance(item, CalloutItem) and item.item_id == first.item_id
    ) == 2
    assert view.command_manager.can_undo is False


def test_delete_object_refuses_cross_class_uuid_collision_before_constraints(
    canvas: Any, qtbot: Any
) -> None:
    """#353: a cross-class duplicate must fail before any graph mutation."""
    from uuid import uuid4

    from open_garden_planner.core.constraints import AnchorRef
    from open_garden_planner.core.measure_snapper import AnchorType

    view = canvas
    scene = view.scene()
    callout = CalloutItem(QPointF(100.0, 100.0), QPointF(20.0, 20.0), "callout")
    arc = ArcItem(QPointF(300.0, 300.0), 60.0, 0.0, 90.0, name="collision")
    arc._item_id = callout.item_id
    scene.addItem(callout)
    scene.addItem(arc)
    graph = scene.constraint_graph
    graph.add_constraint(
        AnchorRef(callout.item_id, AnchorType.CENTER),
        AnchorRef(uuid4(), AnchorType.CENTER),
        100.0,
    )
    constraints_before = graph.to_list()

    server, _ = start_server(_providers(view), write_token=TOKEN, writes_enabled=True)

    async def body(ctx: Any) -> None:
        http_client, ClientSession, url = ctx
        headers = {"Authorization": f"Bearer {TOKEN}"}
        async with (
            http_client(url, headers=headers) as (r, w, _),
            ClientSession(r, w) as session,
        ):
            await session.initialize()
            call = await session.call_tool(
                "delete_object", {"item_id": str(callout.item_id)}
            )
            body.is_error = call.isError  # type: ignore[attr-defined]

    try:
        _run(server, body, qtbot)
    finally:
        server.stop()

    assert body.is_error is True  # type: ignore[attr-defined]
    assert scene.find_item_by_id(callout.item_id) is callout
    assert any(
        isinstance(item, ArcItem) and item.item_id == callout.item_id
        for item in scene.items()
    )
    assert graph.to_list() == constraints_before
    assert view.command_manager.can_undo is False


def test_delete_object_refuses_duplicate_linked_roof_ridge(
    canvas: Any, qtbot: Any
) -> None:
    """#353: linked-ridge resolution is part of the same duplicate preflight."""
    view = canvas
    scene = view.scene()
    house = PolygonItem(
        [QPointF(0.0, 0.0), QPointF(200.0, 0.0), QPointF(200.0, 150.0), QPointF(0.0, 150.0)],
        object_type=ObjectType.HOUSE,
    )
    ridge = PolylineItem(
        [QPointF(100.0, 0.0), QPointF(100.0, 150.0)],
        object_type=ObjectType.ROOF_RIDGE,
    )
    duplicate_ridge = PolylineItem(
        [QPointF(110.0, 0.0), QPointF(110.0, 150.0)],
        object_type=ObjectType.ROOF_RIDGE,
    )
    duplicate_ridge._item_id = ridge.item_id
    house.set_metadata("ridge_item_id", str(ridge.item_id))
    for item in (house, ridge, duplicate_ridge):
        scene.addItem(item)

    server, _ = start_server(_providers(view), write_token=TOKEN, writes_enabled=True)

    async def body(ctx: Any) -> None:
        http_client, ClientSession, url = ctx
        headers = {"Authorization": f"Bearer {TOKEN}"}
        async with (
            http_client(url, headers=headers) as (r, w, _),
            ClientSession(r, w) as session,
        ):
            await session.initialize()
            call = await session.call_tool(
                "delete_object", {"item_id": str(house.item_id)}
            )
            body.is_error = call.isError  # type: ignore[attr-defined]

    try:
        _run(server, body, qtbot)
    finally:
        server.stop()

    assert body.is_error is True  # type: ignore[attr-defined]
    assert scene.find_item_by_id(house.item_id) is house
    assert sum(
        1
        for item in scene.items()
        if isinstance(item, PolylineItem) and item.item_id == ridge.item_id
    ) == 2
    assert view.command_manager.can_undo is False


def test_concurrent_delete_calls_are_serialized_and_fail_closed(
    canvas: Any, qtbot: Any
) -> None:
    """#353: concurrent MCP deletes have one success, never false successes."""
    view = canvas
    scene = view.scene()
    callout = CalloutItem(QPointF(240.0, 240.0), QPointF(40.0, 40.0), "one delete")
    scene.addItem(callout)
    item_id = str(callout.item_id)

    server, _ = start_server(_providers(view), write_token=TOKEN, writes_enabled=True)

    async def body(ctx: Any) -> None:
        http_client, ClientSession, url = ctx
        headers = {"Authorization": f"Bearer {TOKEN}"}
        async with (
            http_client(url, headers=headers) as (r, w, _),
            ClientSession(r, w) as session,
        ):
            await session.initialize()
            calls = await asyncio.gather(
                *(
                    session.call_tool("delete_object", {"item_id": item_id})
                    for _ in range(17)
                )
            )
            body.results = [(call.isError, call.structuredContent) for call in calls]  # type: ignore[attr-defined]

    try:
        _run(server, body, qtbot)
    finally:
        server.stop()

    results = body.results  # type: ignore[attr-defined]
    assert sum(not is_error for is_error, _ in results) == 1
    assert sum(is_error for is_error, _ in results) == 16
    assert scene.find_item_by_id(callout.item_id) is None
    assert view.command_manager.can_undo is True
    view.command_manager.undo()
    assert scene.find_item_by_id(callout.item_id) is not None
    assert view.command_manager.can_undo is False


def test_mcp_undo_redo_share_the_gui_history_stack(
    canvas: Any, qtbot: Any
) -> None:
    """#353: authenticated history tools reverse GUI commands one at a time."""
    view = canvas
    scene = view.scene()
    item = RectangleItem(300.0, 300.0, 80.0, 40.0)
    view.command_manager.execute(CreateItemCommand(scene, item, "rectangle"))
    assert scene.find_item_by_id(item.item_id) is item
    assert view.command_manager.can_undo is True

    server, _ = start_server(_providers(view), write_token=TOKEN, writes_enabled=True)

    async def body(ctx: Any) -> None:
        http_client, ClientSession, url = ctx
        headers = {"Authorization": f"Bearer {TOKEN}"}
        async with (
            http_client(url, headers=headers) as (r, w, _),
            ClientSession(r, w) as session,
        ):
            await session.initialize()
            undo = await session.call_tool("undo", {})
            empty_undo = await session.call_tool("undo", {})
            redo = await session.call_tool("redo", {})
            empty_redo = await session.call_tool("redo", {})
            body.undo = undo.structuredContent  # type: ignore[attr-defined]
            body.redo = redo.structuredContent  # type: ignore[attr-defined]
            body.empty_undo_error = empty_undo.isError  # type: ignore[attr-defined]
            body.empty_redo_error = empty_redo.isError  # type: ignore[attr-defined]

    try:
        _run(server, body, qtbot)
    finally:
        server.stop()

    assert body.undo["action"] == "undo"  # type: ignore[attr-defined]
    assert body.undo["command_description"]  # type: ignore[attr-defined]
    assert body.undo["can_undo"] is False  # type: ignore[attr-defined]
    assert body.undo["can_redo"] is True  # type: ignore[attr-defined]
    assert body.redo["action"] == "redo"  # type: ignore[attr-defined]
    assert body.redo["can_undo"] is True  # type: ignore[attr-defined]
    assert body.redo["can_redo"] is False  # type: ignore[attr-defined]
    assert body.empty_undo_error is True  # type: ignore[attr-defined]
    assert body.empty_redo_error is True  # type: ignore[attr-defined]
    assert scene.find_item_by_id(item.item_id) is item
    assert view.command_manager.can_redo is False
    assert view.command_manager.can_undo is True
    assert _APP_BY_VIEW[id(view)]._project_manager.is_dirty is True


def test_unauthenticated_history_is_rejected_without_mutating_the_stack(
    canvas: Any, qtbot: Any
) -> None:
    """The new history tools obey the same ADR-036 gate as every write."""
    view = canvas
    scene = view.scene()
    item = RectangleItem(320.0, 320.0, 70.0, 35.0)
    view.command_manager.execute(CreateItemCommand(scene, item, "rectangle"))
    server, _ = start_server(_providers(view), write_token=TOKEN, writes_enabled=True)

    async def body(ctx: Any) -> None:
        http_client, ClientSession, url = ctx
        async with (
            http_client(url) as (r, w, _),
            ClientSession(r, w) as session,
        ):
            await session.initialize()
            undo = await session.call_tool("undo", {})
            redo = await session.call_tool("redo", {})
            body.undo_error = undo.isError  # type: ignore[attr-defined]
            body.redo_error = redo.isError  # type: ignore[attr-defined]

    try:
        _run(server, body, qtbot)
    finally:
        server.stop()

    assert body.undo_error is True  # type: ignore[attr-defined]
    assert body.redo_error is True  # type: ignore[attr-defined]
    assert scene.find_item_by_id(item.item_id) is item
    assert view.command_manager.can_undo is True
    assert view.command_manager.can_redo is False


def test_mcp_callout_offsets_reject_hostile_geometry_without_side_effects(
    canvas: Any, qtbot: Any, tmp_path: Path
) -> None:
    """#355: bound signed callout offsets before Qt geometry construction."""
    view = canvas
    scene = view.scene()
    server, _ = start_server(_providers(view), write_token=TOKEN, writes_enabled=True)

    hostile_values = [
        1e308,
        -1e308,
        float("inf"),
        float("-inf"),
        float("nan"),
        None,
    ]

    async def body(ctx: Any) -> None:
        http_client, ClientSession, url = ctx
        headers = {"Authorization": f"Bearer {TOKEN}"}
        async with (
            http_client(url, headers=headers) as (r, w, _),
            ClientSession(r, w) as session,
        ):
            await session.initialize()
            body.hostile = [
                (
                    await session.call_tool(
                        "create_object",
                        {
                            "object_type": "GENERIC_CALLOUT",
                            "x": 200.0,
                            "y": 220.0,
                            "text": "Hostile offset",
                            "box_dx": value,
                            "box_dy": value,
                        },
                    )
                ).isError
                for value in hostile_values
            ]
            null_non_callout = await session.call_tool(
                "create_object",
                {
                    "object_type": "TREE",
                    "x": 220.0,
                    "y": 220.0,
                    "radius": 30.0,
                    "box_dx": None,
                    "box_dy": None,
                },
            )
            body.null_non_callout_error = null_non_callout.isError  # type: ignore[attr-defined]
            valid = await session.call_tool(
                "create_object",
                {
                    "object_type": "GENERIC_CALLOUT",
                    "x": 200.0,
                    "y": 220.0,
                    "text": "Valid signed offset",
                    "box_dx": -120.0,
                    "box_dy": -80.0,
                },
            )
            rendered = await session.call_tool("render_canvas_image", {})
            body.valid = valid.structuredContent  # type: ignore[attr-defined]
            body.valid_error = valid.isError  # type: ignore[attr-defined]
            body.render_error = rendered.isError  # type: ignore[attr-defined]

    try:
        _run(server, body, qtbot)
    finally:
        server.stop()

    assert all(body.hostile), body.hostile  # type: ignore[attr-defined]
    assert body.null_non_callout_error is True  # type: ignore[attr-defined]
    assert body.valid_error is not True  # type: ignore[attr-defined]
    assert body.render_error is not True  # type: ignore[attr-defined]
    assert len([item for item in scene.items() if isinstance(item, CalloutItem)]) == 1
    # Every refusal is before CreateItemCommand, so the undo stack has only the
    # one successful valid-create command.
    assert view.command_manager.can_undo is True
    view.command_manager.undo()
    assert view.command_manager.can_undo is False
    assert not [item for item in scene.items() if isinstance(item, CalloutItem)]

    # The normal path still survives a same-scene save/load round trip.
    valid = CalloutItem(
        QPointF(200.0, 220.0), QPointF(-120.0, -80.0), "Round trip"
    )
    scene.addItem(valid)
    manager = _APP_BY_VIEW[id(view)]._project_manager
    path = tmp_path / "valid-callout.ogp"
    manager.save(scene, path)
    manager.load(scene, path)
    assert len([item for item in scene.items() if isinstance(item, CalloutItem)]) == 1


def test_unauthenticated_move_is_rejected(canvas: Any, qtbot: Any) -> None:
    view = canvas
    scene = view.scene()
    circle = CircleItem(200, 200, 30, object_type=ObjectType.TREE)
    scene.addItem(circle)
    item_id = str(circle.item_id)
    start = circle.sceneBoundingRect().center()

    server, _ = start_server(_providers(view), write_token=TOKEN, writes_enabled=True)

    async def body(ctx: Any) -> None:
        http_client, ClientSession, url = ctx
        # No Authorization header at all.
        async with (
            http_client(url) as (r, w, _),
            ClientSession(r, w) as session,
        ):
            await session.initialize()
            call = await session.call_tool(
                "move_object", {"item_id": item_id, "dx": 50.0, "dy": -25.0}
            )
            body.is_error = call.isError  # type: ignore[attr-defined]

    try:
        _run(server, body, qtbot)
    finally:
        server.stop()

    assert getattr(body, "is_error", False) is True
    # Scene untouched, nothing on the undo stack.
    now = circle.sceneBoundingRect().center()
    assert now.x() == start.x()
    assert now.y() == start.y()
    assert view.command_manager.can_undo is False


def test_resize_object_end_to_end(canvas: Any, qtbot: Any) -> None:
    """US-D2.2: an authenticated resize_object call reaches the scene over the
    real MCP transport, preserves the object's centre, and is one undoable
    step. The in-process orchestration tests live in
    test_agent_api_default_on.py; this pins the transport + auth half."""
    view = canvas
    scene = view.scene()
    item = CircleItem(800.0, 600.0, 40.0, object_type=ObjectType.TREE)
    scene.addItem(item)
    before_centre = item.mapToScene(item.rect().center())

    server, _ = start_server(_providers(view), write_token=TOKEN, writes_enabled=True)

    async def body(ctx: Any) -> None:
        http_client, ClientSession, url = ctx
        headers = {"Authorization": f"Bearer {TOKEN}"}
        async with (
            http_client(url, headers=headers) as (r, w, _),
            ClientSession(r, w) as session,
        ):
            await session.initialize()
            call = await session.call_tool(
                "resize_object", {"item_id": str(item.item_id), "radius": 90.0}
            )
            body.result = call.structuredContent  # type: ignore[attr-defined]

    try:
        _run(server, body, qtbot)
    finally:
        server.stop()

    resized = body.result  # type: ignore[attr-defined]
    assert resized["action"] == "resize"
    assert resized["radius"] == 90.0
    assert item.radius == 90.0
    after_centre = item.mapToScene(item.rect().center())
    assert abs(after_centre.x() - before_centre.x()) < 1e-6
    assert abs(after_centre.y() - before_centre.y()) < 1e-6

    assert view.command_manager.can_undo
    view.command_manager.undo()
    assert item.radius == 40.0


def test_rotate_object_end_to_end(canvas: Any, qtbot: Any) -> None:
    """US-D2.2: rotate_object over the real transport, absolute by default."""
    view = canvas
    scene = view.scene()
    item = CircleItem(1200.0, 900.0, 50.0, object_type=ObjectType.SHRUB)
    scene.addItem(item)

    server, _ = start_server(_providers(view), write_token=TOKEN, writes_enabled=True)

    async def body(ctx: Any) -> None:
        http_client, ClientSession, url = ctx
        headers = {"Authorization": f"Bearer {TOKEN}"}
        async with (
            http_client(url, headers=headers) as (r, w, _),
            ClientSession(r, w) as session,
        ):
            await session.initialize()
            first = await session.call_tool(
                "rotate_object", {"item_id": str(item.item_id), "angle": 45.0}
            )
            second = await session.call_tool(
                "rotate_object",
                {"item_id": str(item.item_id), "angle": 45.0, "relative": True},
            )
            body.first = first.structuredContent  # type: ignore[attr-defined]
            body.second = second.structuredContent  # type: ignore[attr-defined]

    try:
        _run(server, body, qtbot)
    finally:
        server.stop()

    assert body.first["rotation_deg"] == 45.0  # type: ignore[attr-defined]
    assert body.second["rotation_deg"] == 90.0  # type: ignore[attr-defined]
    assert item.rotation_angle == 90.0

    view.command_manager.undo()
    assert item.rotation_angle == 45.0


def test_unauthenticated_resize_and_rotate_are_rejected(
    canvas: Any, qtbot: Any
) -> None:
    """The ADR-036 double gate covers the D2.2 tools too. A write tool that
    forgot its _require_write_auth call would pass every other test in this
    file — this is the one that catches it."""
    view = canvas
    scene = view.scene()
    item = CircleItem(400.0, 400.0, 30.0, object_type=ObjectType.TREE)
    scene.addItem(item)

    server, _ = start_server(_providers(view), write_token=TOKEN, writes_enabled=True)

    async def body(ctx: Any) -> None:
        http_client, ClientSession, url = ctx
        async with (
            http_client(url) as (r, w, _),
            ClientSession(r, w) as session,
        ):
            await session.initialize()
            resize = await session.call_tool(
                "resize_object", {"item_id": str(item.item_id), "radius": 99.0}
            )
            rotate = await session.call_tool(
                "rotate_object", {"item_id": str(item.item_id), "angle": 90.0}
            )
            body.resize_error = resize.isError  # type: ignore[attr-defined]
            body.rotate_error = rotate.isError  # type: ignore[attr-defined]

    try:
        _run(server, body, qtbot)
    finally:
        server.stop()

    assert body.resize_error is True  # type: ignore[attr-defined]
    assert body.rotate_error is True  # type: ignore[attr-defined]
    # And the scene is untouched — a rejected write must not half-apply.
    assert item.radius == 30.0
    assert item.rotation_angle == 0.0
    assert view.command_manager.can_undo is False


def test_set_species_and_set_parent_bed_end_to_end(canvas: Any, qtbot: Any) -> None:
    """US-D2.3 over the real MCP transport.

    Added after a senior-review finding: both D2.3 tools were reachable only
    in-process, so nothing exercised their WriteResult(**result) construction or
    their token gate over the wire — the exact gap the resize/rotate transport
    tests were written to close for D2.2.
    """
    view = canvas
    scene = view.scene()
    bed = RectangleItem(500, 500, 400, 300, object_type=ObjectType.RAISED_BED)
    plant = CircleItem(2000.0, 2000.0, 25.0, object_type=ObjectType.PERENNIAL)
    scene.addItem(bed)
    scene.addItem(plant)
    # Assert the SCENE CENTRE, not pos: set_species resizes the footprint to
    # the species' mature size, and set_radius_centered holds the scene centre
    # while pos necessarily moves with the rect origin. pos would fail here
    # for a reason that has nothing to do with the link change under test.
    plant_centre_before = plant.mapToScene(plant.rect().center())

    server, _ = start_server(_providers(view), write_token=TOKEN, writes_enabled=True)

    async def body(ctx: Any) -> None:
        http_client, ClientSession, url = ctx
        headers = {"Authorization": f"Bearer {TOKEN}"}
        async with (
            http_client(url, headers=headers) as (r, w, _),
            ClientSession(r, w) as session,
        ):
            await session.initialize()
            spec = await session.call_tool(
                "set_species",
                {"item_id": str(plant.item_id), "species": "Tomato"},
            )
            link = await session.call_tool(
                "set_parent_bed",
                {"item_id": str(plant.item_id), "bed_id": str(bed.item_id)},
            )
            body.species = spec.structuredContent  # type: ignore[attr-defined]
            body.link = link.structuredContent  # type: ignore[attr-defined]

    try:
        _run(server, body, qtbot)
    finally:
        server.stop()

    species = body.species  # type: ignore[attr-defined]
    link = body.link  # type: ignore[attr-defined]
    assert species["action"] == "set_species"
    assert species["species_key"] == "Solanum lycopersicum"
    assert link["action"] == "set_parent_bed"
    assert link["bed_membership_changed"] is True
    assert link["new_parent_bed_id"] == str(bed.item_id)
    # The plant sits far outside the bed, so the link is valid but not geometric.
    assert link["link_is_geometric"] is False
    # A link change must not move the plant.
    plant_centre_after = plant.mapToScene(plant.rect().center())
    assert plant_centre_after.x() == pytest.approx(plant_centre_before.x())
    assert plant_centre_after.y() == pytest.approx(plant_centre_before.y())
    assert plant.parent_bed_id == bed.item_id

    view.command_manager.undo()
    assert plant.parent_bed_id is None


def test_unauthenticated_species_and_parent_bed_are_rejected(
    canvas: Any, qtbot: Any
) -> None:
    """The ADR-036 double gate covers the D2.3 tools too.

    Senior-review finding: the equivalent test existed for resize/rotate only,
    so a D2.3 tool that forgot its _require_write_auth call would have passed
    every other test in this file.
    """
    view = canvas
    scene = view.scene()
    bed = RectangleItem(500, 500, 400, 300, object_type=ObjectType.RAISED_BED)
    plant = CircleItem(600.0, 600.0, 25.0, object_type=ObjectType.PERENNIAL)
    scene.addItem(bed)
    scene.addItem(plant)

    server, _ = start_server(_providers(view), write_token=TOKEN, writes_enabled=True)

    async def body(ctx: Any) -> None:
        http_client, ClientSession, url = ctx
        async with (
            http_client(url) as (r, w, _),
            ClientSession(r, w) as session,
        ):
            await session.initialize()
            spec = await session.call_tool(
                "set_species", {"item_id": str(plant.item_id), "species": "Tomato"}
            )
            link = await session.call_tool(
                "set_parent_bed",
                {"item_id": str(plant.item_id), "bed_id": str(bed.item_id)},
            )
            body.species_error = spec.isError  # type: ignore[attr-defined]
            body.link_error = link.isError  # type: ignore[attr-defined]

    try:
        _run(server, body, qtbot)
    finally:
        server.stop()

    assert body.species_error is True  # type: ignore[attr-defined]
    assert body.link_error is True  # type: ignore[attr-defined]
    assert plant.metadata.get("plant_species") is None
    assert plant.parent_bed_id is None
    assert view.command_manager.can_undo is False


# --- US-D2.6: low-level geometry escape hatches ----------------------------


def test_set_object_position_is_absolute_move_equivalent_end_to_end(
    canvas: Any, qtbot: Any
) -> None:
    """Absolute placement lands exactly where the equivalent relative move does."""
    view = canvas
    scene = view.scene()
    positioned = CircleItem(200.0, 200.0, 30.0, object_type=ObjectType.TREE)
    moved = CircleItem(200.0, 200.0, 30.0, object_type=ObjectType.TREE)
    scene.addItem(positioned)
    scene.addItem(moved)
    target_x, target_y = 700.0, 650.0

    server, _ = start_server(_providers(view), write_token=TOKEN, writes_enabled=True)

    async def body(ctx: Any) -> None:
        http_client, ClientSession, url = ctx
        headers = {"Authorization": f"Bearer {TOKEN}"}
        async with (
            http_client(url, headers=headers) as (r, w, _),
            ClientSession(r, w) as session,
        ):
            await session.initialize()
            absolute = await session.call_tool(
                "set_object_position",
                {
                    "item_id": str(positioned.item_id),
                    "x": target_x,
                    "y": target_y,
                },
            )
            relative = await session.call_tool(
                "move_object",
                {
                    "item_id": str(moved.item_id),
                    "dx": target_x - 200.0,
                    "dy": target_y - 200.0,
                },
            )
            positioned_read = await session.call_tool(
                "get_object", {"item_id": str(positioned.item_id)}
            )
            moved_read = await session.call_tool(
                "get_object", {"item_id": str(moved.item_id)}
            )
            body.absolute = absolute.structuredContent  # type: ignore[attr-defined]
            body.relative = relative.structuredContent  # type: ignore[attr-defined]
            body.positioned_read = positioned_read.structuredContent["result"]  # type: ignore[attr-defined]
            body.moved_read = moved_read.structuredContent["result"]  # type: ignore[attr-defined]
            body.errors = [
                absolute.isError,
                relative.isError,
                positioned_read.isError,
                moved_read.isError,
            ]

    try:
        _run(server, body, qtbot)
    finally:
        server.stop()

    assert body.errors == [False, False, False, False]  # type: ignore[attr-defined]
    assert body.absolute["action"] == "set_position"  # type: ignore[attr-defined]
    assert body.positioned_read["center_x_cm"] == target_x  # type: ignore[attr-defined]
    assert body.positioned_read["center_y_cm"] == target_y  # type: ignore[attr-defined]
    assert body.moved_read["center_x_cm"] == target_x  # type: ignore[attr-defined]
    assert body.moved_read["center_y_cm"] == target_y  # type: ignore[attr-defined]
    assert len(view.command_manager._undo_stack) == 2
    view.command_manager.undo()
    view.command_manager.undo()
    assert positioned.scenePos() == moved.scenePos()


def test_geometry_frames_and_vertex_commands_have_exact_undo_semantics(
    canvas: Any, qtbot: Any
) -> None:
    """US-D2.6 frame agreement, no-op refusal, and one-step vertex undo."""
    import copy

    from open_garden_planner.ui.canvas.geometry_apply import apply_rotation

    view = canvas
    scene = view.scene()
    manager = _APP_BY_VIEW[id(view)]._project_manager
    polygon = PolygonItem(
        [
            QPointF(0.0, 0.0),
            QPointF(180.0, 0.0),
            QPointF(140.0, 120.0),
            QPointF(20.0, 90.0),
        ],
        object_type=ObjectType.GARDEN_BED,
    )
    apply_rotation(polygon, 215.0)
    triangle = PolygonItem(
        [QPointF(600.0, 100.0), QPointF(800.0, 100.0), QPointF(720.0, 260.0)],
        object_type=ObjectType.GARDEN_BED,
    )
    scene.addItem(polygon)
    scene.addItem(triangle)
    baseline = copy.deepcopy(manager._serialize_item(polygon))
    assert baseline is not None

    server, _ = start_server(_providers(view), write_token=TOKEN, writes_enabled=True)

    async def body(ctx: Any) -> None:
        http_client, ClientSession, url = ctx
        async with http_client(url) as (r, w, _), ClientSession(r, w) as session:
            await session.initialize()
            read = await session.call_tool(
                "get_geometry", {"item_id": str(polygon.item_id)}
            )
            body.geometry = read.structuredContent  # type: ignore[attr-defined]
            body.read_error = read.isError  # type: ignore[attr-defined]

        headers = {"Authorization": f"Bearer {TOKEN}"}
        async with (
            http_client(url, headers=headers) as (r, w, _),
            ClientSession(r, w) as session,
        ):
            await session.initialize()
            too_small = await session.call_tool(
                "delete_vertex",
                {"item_id": str(triangle.item_id), "index": 0},
            )
            first = body.geometry["vertices"][0]  # type: ignore[attr-defined]
            unchanged = await session.call_tool(
                "set_vertex",
                {
                    "item_id": str(polygon.item_id),
                    "index": 0,
                    "x": first["x_cm"],
                    "y": first["y_cm"],
                },
            )
            body.noop_stack = len(view.command_manager._undo_stack)  # type: ignore[attr-defined]
            body.noop_dirty = manager.is_dirty  # type: ignore[attr-defined]
            moved = await session.call_tool(
                "set_vertex",
                {
                    "item_id": str(polygon.item_id),
                    "index": 0,
                    "x": first["x_cm"] + 25.0,
                    "y": first["y_cm"] + 10.0,
                },
            )
            restored = await session.call_tool(
                "set_vertex",
                {
                    "item_id": str(polygon.item_id),
                    "index": 0,
                    "x": first["x_cm"],
                    "y": first["y_cm"],
                },
            )
            added = await session.call_tool(
                "add_vertex",
                {
                    "item_id": str(polygon.item_id),
                    "index": 1,
                    "x": 500.0,
                    "y": 500.0,
                },
            )
            deleted = await session.call_tool(
                "delete_vertex",
                {"item_id": str(polygon.item_id), "index": 1},
            )
            body.too_small_error = too_small.isError  # type: ignore[attr-defined]
            body.noop_error = unchanged.isError  # type: ignore[attr-defined]
            body.set_results = [  # type: ignore[attr-defined]
                moved.structuredContent,
                restored.structuredContent,
            ]
            body.added = added.structuredContent  # type: ignore[attr-defined]
            body.deleted = deleted.structuredContent  # type: ignore[attr-defined]
            body.write_errors = [  # type: ignore[attr-defined]
                moved.isError,
                restored.isError,
                added.isError,
                deleted.isError,
            ]

    try:
        _run(server, body, qtbot)
    finally:
        server.stop()

    assert body.read_error is False  # type: ignore[attr-defined]
    assert body.too_small_error is True  # type: ignore[attr-defined]
    assert body.noop_error is True  # type: ignore[attr-defined]
    assert body.noop_stack == 0  # type: ignore[attr-defined]
    assert body.noop_dirty is False  # type: ignore[attr-defined]
    assert body.write_errors == [False] * 4  # type: ignore[attr-defined]
    assert body.geometry["vertex_count"] == 4  # type: ignore[attr-defined]
    assert body.geometry["vertex_editable"] is True  # type: ignore[attr-defined]
    assert manager._serialize_item(polygon) == baseline
    assert len(view.command_manager._undo_stack) == 4
    # Since #443 a vertex write on a plant-parent (this GARDEN_BED) is one
    # CompoundCommand whose first step is the vertex command: the membership
    # corrections ride in the SAME undo entry. The primary step is unchanged.
    def _primary(command: Any) -> Any:
        return command.commands[0] if hasattr(command, "commands") else command

    assert [type(_primary(command)).__name__ for command in view.command_manager._undo_stack] == [
        "MoveVertexCommand",
        "MoveVertexCommand",
        "AddVertexCommand",
        "DeleteVertexCommand",
    ]
    assert body.set_results[0]["vertex_index"] == 0  # type: ignore[attr-defined]
    assert body.added["vertex_count"] == 5  # type: ignore[attr-defined]
    assert body.deleted["vertex_count"] == 4  # type: ignore[attr-defined]

    for _ in range(4):
        view.command_manager.undo()
    assert manager._serialize_item(polygon) == baseline
    assert view.command_manager.can_undo is False
    assert len(view.command_manager._redo_stack) == 4

    # Redo in original chronology: the two real moves first, then add restores
    # the fifth point and delete returns to the four-point baseline.
    for _ in range(2):
        view.command_manager.redo()
    assert all(
        type(_primary(command)).__name__ == "MoveVertexCommand"
        for command in view.command_manager._undo_stack
    )
    view.command_manager.redo()
    assert type(_primary(view.command_manager._undo_stack[-1])).__name__ == "AddVertexCommand"
    assert polygon._get_vertex_count() == 5
    inserted = polygon.mapToScene(polygon._get_vertex_position(1))
    assert inserted.x() == pytest.approx(500.0, abs=1e-9)
    assert inserted.y() == pytest.approx(500.0, abs=1e-9)
    view.command_manager.redo()
    assert type(_primary(view.command_manager._undo_stack[-1])).__name__ == "DeleteVertexCommand"
    assert polygon._get_vertex_count() == 4

    for _ in range(4):
        view.command_manager.undo()
    assert manager._serialize_item(polygon) == baseline
    assert view.command_manager.can_undo is False


def test_constrained_geometry_read_and_every_d26_write_keep_the_constraint(
    canvas: Any, qtbot: Any
) -> None:
    """US-D2.6 refused these writes on a constrained shape; #825 follows the GUI's rules.
    A move places the shape and its DISTANCE partner follows in the same step (listed).
    The vertex writes do what the GUI's vertex editing does, which never moves another
    object: each would move the shape's centre off its DISTANCE, so each is refused with
    nothing changed: the shape's saved geometry, the constraint, the undo stack and the
    document's clean state are exactly as before."""
    import copy

    from open_garden_planner.core.constraints import AnchorRef
    from open_garden_planner.core.measure_snapper import AnchorType

    view = canvas
    scene = view.scene()
    manager = _APP_BY_VIEW[id(view)]._project_manager
    polygon = PolygonItem(
        [QPointF(100.0, 100.0), QPointF(300.0, 100.0), QPointF(220.0, 260.0)],
        object_type=ObjectType.GARDEN_BED,
    )
    other = RectangleItem(700.0, 500.0, 100.0, 80.0)
    scene.addItem(polygon)
    scene.addItem(other)
    constraint = scene.constraint_graph.add_constraint(
        AnchorRef(polygon.item_id, AnchorType.CENTER),
        AnchorRef(other.item_id, AnchorType.CENTER),
        300.0,
    )
    graph_before = scene.constraint_graph.to_list()
    undo_before = view.command_manager.undo_depth
    headers = {"Authorization": f"Bearer {TOKEN}"}
    vertex_requests = [
        (
            "set_vertex",
            {"item_id": str(polygon.item_id), "index": 0, "x": 120.0, "y": 130.0},
        ),
        (
            "add_vertex",
            {"item_id": str(polygon.item_id), "index": 1, "x": 400.0, "y": 400.0},
        ),
        ("delete_vertex", {"item_id": str(polygon.item_id), "index": 0}),
    ]

    server, _ = start_server(_providers(view), write_token=TOKEN, writes_enabled=True)

    async def move(ctx: Any) -> None:
        http_client, ClientSession, url = ctx
        async with http_client(url) as (r, w, _), ClientSession(r, w) as session:
            await session.initialize()
            read = await session.call_tool(
                "get_geometry", {"item_id": str(polygon.item_id)}
            )
            move.geometry = read.structuredContent  # type: ignore[attr-defined]
            move.read_error = read.isError  # type: ignore[attr-defined]
        async with (
            http_client(url, headers=headers) as (r, w, _),
            ClientSession(r, w) as session,
        ):
            await session.initialize()
            call = await session.call_tool(
                "set_object_position",
                {"item_id": str(polygon.item_id), "x": 500.0, "y": 500.0},
            )
            move.error = call.isError  # type: ignore[attr-defined]
            move.moved = {  # type: ignore[attr-defined]
                row["item_id"] for row in call.structuredContent["moved_objects"]
            }

    async def vertex_writes(ctx: Any) -> None:
        http_client, ClientSession, url = ctx
        async with (
            http_client(url, headers=headers) as (r, w, _),
            ClientSession(r, w) as session,
        ):
            await session.initialize()
            vertex_writes.errors, vertex_writes.held = [], []  # type: ignore[attr-defined]
            for name, args in vertex_requests:
                call = await session.call_tool(name, args)
                vertex_writes.errors.append(call.isError)  # type: ignore[attr-defined]
                listed = await session.call_tool("list_constraints", {})
                vertex_writes.held.append(  # type: ignore[attr-defined]
                    [row["satisfied"] for row in listed.structuredContent["constraints"]])

    try:
        _run(server, move, qtbot)
        assert move.read_error is False  # type: ignore[attr-defined]
        assert move.error is False  # type: ignore[attr-defined]
        # The solve places the partner (the pair starts farther apart than its
        # DISTANCE), so it is listed with the shape.
        assert {str(polygon.item_id), str(other.item_id)} <= move.moved  # type: ignore[attr-defined]
        assert view.command_manager.undo_depth == undo_before + 1
        manager.mark_clean()
        baseline = copy.deepcopy(manager._serialize_item(polygon))
        assert baseline is not None
        _run(server, vertex_writes, qtbot)
    finally:
        server.stop()

    assert vertex_writes.errors == [True, True, True]  # type: ignore[attr-defined]
    assert vertex_writes.held == [[True]] * 3  # type: ignore[attr-defined]
    assert move.geometry["is_constrained"] is True  # type: ignore[attr-defined]
    assert move.geometry["constraints"][0]["constraint_id"] == str(  # type: ignore[attr-defined]
        constraint.constraint_id
    )
    assert manager._serialize_item(polygon) == baseline
    assert scene.constraint_graph.to_list() == graph_before
    assert view.command_manager.undo_depth == undo_before + 1
    assert manager.is_dirty is False


def test_unauthenticated_d26_writes_are_rejected_without_side_effects(
    canvas: Any, qtbot: Any
) -> None:
    """Every D2.6 mutation obeys the existing ADR-036 double gate."""
    view = canvas
    scene = view.scene()
    polygon = PolygonItem(
        [QPointF(100.0, 100.0), QPointF(300.0, 100.0), QPointF(220.0, 260.0)],
        object_type=ObjectType.GARDEN_BED,
    )
    scene.addItem(polygon)
    original = [QPointF(point) for point in polygon.polygon()]

    server, _ = start_server(_providers(view), write_token=TOKEN, writes_enabled=True)

    requests = [
        ("set_object_position", {"item_id": str(polygon.item_id), "x": 500.0, "y": 500.0}),
        (
            "set_vertex",
            {"item_id": str(polygon.item_id), "index": 0, "x": 120.0, "y": 130.0},
        ),
        (
            "add_vertex",
            {"item_id": str(polygon.item_id), "index": 1, "x": 400.0, "y": 400.0},
        ),
        ("delete_vertex", {"item_id": str(polygon.item_id), "index": 0}),
    ]

    async def body(ctx: Any) -> None:
        http_client, ClientSession, url = ctx
        async with http_client(url) as (r, w, _), ClientSession(r, w) as session:
            await session.initialize()
            calls = [await session.call_tool(name, args) for name, args in requests]
            body.errors = [call.isError for call in calls]

    try:
        _run(server, body, qtbot)
    finally:
        server.stop()

    assert body.errors == [True, True, True, True]  # type: ignore[attr-defined]
    assert [QPointF(point) for point in polygon.polygon()] == original
    assert view.command_manager.can_undo is False


def test_d26_hostile_geometry_is_refused_over_real_transport(
    canvas: Any, qtbot: Any
) -> None:
    """Finite/reachable validation must run before Pydantic/Qt can coerce input."""
    view = canvas
    scene = view.scene()
    polygon = PolygonItem(
        [QPointF(100.0, 100.0), QPointF(300.0, 100.0), QPointF(220.0, 260.0)],
        object_type=ObjectType.GARDEN_BED,
    )
    scene.addItem(polygon)
    original = [QPointF(point) for point in polygon.polygon()]

    server, _ = start_server(_providers(view), write_token=TOKEN, writes_enabled=True)

    requests = [
        (
            "set_object_position",
            {
                "item_id": str(polygon.item_id),
                "x": float("inf"),
                "y": 200.0,
            },
        ),
        (
            "set_vertex",
            {
                "item_id": str(polygon.item_id),
                "index": 0,
                "x": float("nan"),
                "y": 120.0,
            },
        ),
        (
            "add_vertex",
            {
                "item_id": str(polygon.item_id),
                "index": 1,
                "x": float("-inf"),
                "y": 300.0,
            },
        ),
    ]

    async def body(ctx: Any) -> None:
        http_client, ClientSession, url = ctx
        headers = {"Authorization": f"Bearer {TOKEN}"}
        async with (
            http_client(url, headers=headers) as (r, w, _),
            ClientSession(r, w) as session,
        ):
            await session.initialize()
            calls = [await session.call_tool(name, args) for name, args in requests]
            body.errors = [call.isError for call in calls]

    try:
        _run(server, body, qtbot)
    finally:
        server.stop()

    assert body.errors == [True, True, True]  # type: ignore[attr-defined]
    assert [QPointF(point) for point in polygon.polygon()] == original
    assert view.command_manager.can_undo is False
    assert _APP_BY_VIEW[id(view)]._project_manager.is_dirty is False


# --- issue #338: arrange_object over the real transport ---------------------
#
# build_arrange_command (and every non-#338 caller of it) requires items to sit
# on a REAL layer -- a bare item constructed without layer_id (as every other
# test in this file does) is deliberately excluded from stacking (see
# ui/canvas/arrange.py's eligibility filter), so these tests give both
# rectangles the scene's active layer explicitly.


def _add_overlapping_rects(scene: Any) -> tuple[Any, Any]:
    """Two overlapping GARDEN_BED rectangles on the scene's active layer.

    Added in order rect_a then rect_b, so rect_a starts at the BACK (lower
    stacking rank) and rect_b at the FRONT -- the shape every arrange test
    below needs to flip.
    """
    layer_id = scene.active_layer.id
    rect_a = RectangleItem(
        100, 100, 100, 100, object_type=ObjectType.GARDEN_BED, layer_id=layer_id
    )
    rect_b = RectangleItem(
        150, 150, 100, 100, object_type=ObjectType.GARDEN_BED, layer_id=layer_id
    )
    scene.addItem(rect_a)
    scene.addItem(rect_b)
    assert list(scene._normalized_layer_order(layer_id)) == [rect_a, rect_b]
    return rect_a, rect_b


def test_unauthenticated_arrange_is_rejected(canvas: Any, qtbot: Any) -> None:
    view = canvas
    scene = view.scene()
    rect_a, _rect_b = _add_overlapping_rects(scene)
    layer_id = rect_a.layer_id
    before_order = list(scene._normalized_layer_order(layer_id))

    server, _ = start_server(_providers(view), write_token=TOKEN, writes_enabled=True)

    async def body(ctx: Any) -> None:
        http_client, ClientSession, url = ctx
        async with (
            http_client(url) as (r, w, _),
            ClientSession(r, w) as session,
        ):
            await session.initialize()
            call = await session.call_tool(
                "arrange_object",
                {"item_id": str(rect_a.item_id), "action": "bring_to_front"},
            )
            body.is_error = call.isError  # type: ignore[attr-defined]

    try:
        _run(server, body, qtbot)
    finally:
        server.stop()

    assert body.is_error is True  # type: ignore[attr-defined]
    assert list(scene._normalized_layer_order(layer_id)) == before_order
    assert view.command_manager.can_undo is False


def test_arrange_object_bring_to_front_end_to_end(canvas: Any, qtbot: Any) -> None:
    """US-338: an authenticated arrange_object call on the BACK item of two
    overlapping rects flips their z order, in exactly one undo step."""
    view = canvas
    scene = view.scene()
    rect_a, rect_b = _add_overlapping_rects(scene)
    layer_id = rect_a.layer_id

    server, _ = start_server(_providers(view), write_token=TOKEN, writes_enabled=True)

    async def body(ctx: Any) -> None:
        http_client, ClientSession, url = ctx
        headers = {"Authorization": f"Bearer {TOKEN}"}
        async with (
            http_client(url, headers=headers) as (r, w, _),
            ClientSession(r, w) as session,
        ):
            await session.initialize()
            call = await session.call_tool(
                "arrange_object",
                {"item_id": str(rect_a.item_id), "action": "bring_to_front"},
            )
            body.result = call.structuredContent  # type: ignore[attr-defined]

    try:
        _run(server, body, qtbot)
    finally:
        server.stop()

    result = body.result  # type: ignore[attr-defined]
    assert result["action"] == "arrange"
    assert result["stack_index"] == 1
    # rect_a is now the FRONT item of the two -- the z order flipped.
    assert list(scene._normalized_layer_order(layer_id)) == [rect_b, rect_a]
    assert rect_a.zValue() > rect_b.zValue()

    assert view.command_manager.can_undo
    view.command_manager.undo()
    assert list(scene._normalized_layer_order(layer_id)) == [rect_a, rect_b]
    assert view.command_manager.can_undo is False


def test_arrange_object_second_identical_call_refuses(canvas: Any, qtbot: Any) -> None:
    """Once at the front, a second bring_to_front is a no-op refusal that
    pushes nothing to the undo stack -- the first call's step is the only one."""
    view = canvas
    scene = view.scene()
    rect_a, _rect_b = _add_overlapping_rects(scene)

    server, _ = start_server(_providers(view), write_token=TOKEN, writes_enabled=True)

    async def body(ctx: Any) -> None:
        http_client, ClientSession, url = ctx
        headers = {"Authorization": f"Bearer {TOKEN}"}
        async with (
            http_client(url, headers=headers) as (r, w, _),
            ClientSession(r, w) as session,
        ):
            await session.initialize()
            first = await session.call_tool(
                "arrange_object",
                {"item_id": str(rect_a.item_id), "action": "bring_to_front"},
            )
            second = await session.call_tool(
                "arrange_object",
                {"item_id": str(rect_a.item_id), "action": "bring_to_front"},
            )
            body.first_error = first.isError  # type: ignore[attr-defined]
            body.second_error = second.isError  # type: ignore[attr-defined]

    try:
        _run(server, body, qtbot)
    finally:
        server.stop()

    assert body.first_error is not True  # type: ignore[attr-defined]
    assert body.second_error is True  # type: ignore[attr-defined]
    # The first call pushed exactly one undo step; the refused second pushed none.
    assert view.command_manager.can_undo
    view.command_manager.undo()
    assert view.command_manager.can_undo is False


# --- US-D2.4: layer tools over the real transport ----------------------------
#
# Read -> write -> undo over a real MCP client, per the issue's acceptance
# criteria: list_layers exposes ids, create_layer adds at the top AND activates
# (so the ids round-trip into set_object_layer), and Ctrl+Z restores the
# object's ORIGINAL layer. The fixture above supplies the production
# GardenPlannerApp provider graph; test_agent_api_default_on.py additionally
# pins refusal branches directly on the app for deterministic edge coverage.


def test_layer_tools_read_write_undo_end_to_end(canvas: Any, qtbot: Any) -> None:
    from uuid import UUID

    view = canvas
    scene = view.scene()
    original_layer_id = scene.active_layer.id
    rect = RectangleItem(
        100, 100, 80, 40,
        object_type=ObjectType.GENERIC_RECTANGLE,
        layer_id=original_layer_id,
    )
    scene.addItem(rect)

    server, _ = start_server(_providers(view), write_token=TOKEN, writes_enabled=True)

    async def body(ctx: Any) -> None:
        http_client, ClientSession, url = ctx
        headers = {"Authorization": f"Bearer {TOKEN}"}
        async with (
            http_client(url, headers=headers) as (r, w, _),
            ClientSession(r, w) as session,
        ):
            await session.initialize()
            before = await session.call_tool("list_layers", {})
            created = await session.call_tool("create_layer", {"name": "Agent Layer"})
            after = await session.call_tool("list_layers", {})
            moved = await session.call_tool(
                "set_object_layer",
                {
                    "item_id": str(rect.item_id),
                    "layer_id": created.structuredContent["layer_id"],
                },
            )
            renamed = await session.call_tool(
                "rename_layer",
                {
                    "layer_id": created.structuredContent["layer_id"],
                    "name": "Renamed Agent Layer",
                },
            )
            property_changed = await session.call_tool(
                "set_layer_property",
                {
                    "layer_id": created.structuredContent["layer_id"],
                    "opacity": 0.5,
                },
            )
            active = await session.call_tool(
                "set_active_layer", {"layer_id": str(original_layer_id)}
            )
            deleted = await session.call_tool(
                "delete_layer",
                {"layer_id": created.structuredContent["layer_id"]},
            )
            summary = await session.call_tool("get_plan_summary", {})
            body.before = before.structuredContent["result"]  # type: ignore[attr-defined]
            body.created = created.structuredContent  # type: ignore[attr-defined]
            body.after = after.structuredContent["result"]  # type: ignore[attr-defined]
            body.moved = moved.structuredContent  # type: ignore[attr-defined]
            body.moved_error = moved.isError  # type: ignore[attr-defined]
            body.renamed = renamed.structuredContent  # type: ignore[attr-defined]
            body.property_changed = property_changed.structuredContent  # type: ignore[attr-defined]
            body.active = active.structuredContent  # type: ignore[attr-defined]
            body.deleted = deleted.structuredContent  # type: ignore[attr-defined]
            body.summary_layers = summary.structuredContent["layers"]  # type: ignore[attr-defined]

    try:
        _run(server, body, qtbot)
    finally:
        server.stop()

# list_layers before: the scene's one default layer, active, carrying the rect.
    assert len(body.before) == 1  # type: ignore[attr-defined]
    assert body.before[0]["layer_id"] == str(original_layer_id)  # type: ignore[attr-defined]
    assert body.before[0]["is_active"] is True  # type: ignore[attr-defined]
    assert body.before[0]["object_count"] == 1  # type: ignore[attr-defined]

    # create_layer: new id, and the after-list shows it on TOP and ACTIVE.
    new_layer_id = body.created["layer_id"]  # type: ignore[attr-defined]
    assert body.created["action"] == "create_layer"  # type: ignore[attr-defined]
    assert body.created["item_id"] is None  # type: ignore[attr-defined]
    assert len(body.after) == 2  # type: ignore[attr-defined]
    assert body.after[0]["layer_id"] == new_layer_id  # type: ignore[attr-defined]
    assert body.after[0]["name"] == "Agent Layer"  # type: ignore[attr-defined]
    assert body.after[0]["is_active"] is True  # type: ignore[attr-defined]
    assert body.after[1]["is_active"] is False  # type: ignore[attr-defined]
    assert body.after[0]["z_order"] > body.after[1]["z_order"]  # type: ignore[attr-defined]

    # set_object_layer with the id that came back from create_layer: the object
    # moved, and PlanSummary.layers agrees with list_layers.
    assert body.moved_error is not True  # type: ignore[attr-defined]
    assert body.moved["action"] == "set_object_layer"  # type: ignore[attr-defined]
    assert body.moved["layer_id"] == new_layer_id  # type: ignore[attr-defined]
    assert body.renamed["action"] == "rename_layer"  # type: ignore[attr-defined]
    assert body.property_changed["action"] == "set_layer_property"  # type: ignore[attr-defined]
    assert body.active["action"] == "set_active_layer"  # type: ignore[attr-defined]
    assert body.deleted["action"] == "delete_layer"  # type: ignore[attr-defined]
    assert scene.get_layer_by_id(UUID(new_layer_id)) is None
    assert rect.layer_id == original_layer_id
    assert scene.active_layer.id == original_layer_id
    counts = {lyr["layer_id"]: lyr["object_count"] for lyr in body.summary_layers}  # type: ignore[attr-defined]
    assert counts == {str(original_layer_id): 1}

    # Five document writes (create, move, rename, property, delete) each add
    # exactly one undo entry; set_active_layer deliberately adds none.
    for _ in range(5):
        view.command_manager.undo()
    assert len(scene.layers) == 1
    assert scene.layers[0].id == original_layer_id
    assert rect.layer_id == original_layer_id
    assert view.command_manager.can_undo is False


def test_unauthenticated_layer_tools_are_rejected(canvas: Any, qtbot: Any) -> None:
    """The ADR-036 gate covers every D2.4 layer write tool, and a rejected call
    leaves the scene AND the undo stack untouched."""
    view = canvas
    scene = view.scene()
    layer_id = str(scene.active_layer.id)
    rect = RectangleItem(
        100, 100, 80, 40,
        object_type=ObjectType.GENERIC_RECTANGLE,
        layer_id=scene.active_layer.id,
    )
    scene.addItem(rect)
    layers_before = len(scene.layers)

    server, _ = start_server(_providers(view), write_token=TOKEN, writes_enabled=True)

    calls = [
        ("set_object_layer", {"item_id": str(rect.item_id), "layer_id": layer_id}),
        ("create_layer", {"name": "Sneaky"}),
        ("rename_layer", {"layer_id": layer_id, "name": "Sneaky"}),
        ("delete_layer", {"layer_id": layer_id}),
        ("set_active_layer", {"layer_id": layer_id}),
        ("set_layer_property", {"layer_id": layer_id, "visible": False}),
    ]

    async def body(ctx: Any) -> None:
        http_client, ClientSession, url = ctx
        async with (
            http_client(url) as (r, w, _),  # NO Authorization header
            ClientSession(r, w) as session,
        ):
            await session.initialize()
            body.errors = [
                (await session.call_tool(name, args)).isError
                for name, args in calls
            ]  # type: ignore[attr-defined]

    try:
        _run(server, body, qtbot)
    finally:
        server.stop()

    assert body.errors == [True] * len(calls)  # type: ignore[attr-defined]
    assert len(scene.layers) == layers_before
    assert scene.layers[0].name != "Sneaky"
    assert rect.layer_id == scene.active_layer.id
    assert rect.isVisible()
    assert view.command_manager.can_undo is False


def test_create_object_is_clamped_to_the_canvas(canvas: Any, qtbot: Any) -> None:
    """issue #380: an off-plan create is clamped on-plan instead of stranded."""
    from uuid import UUID

    view = canvas
    scene = view.scene()
    canvas_rect = scene.canvas_rect

    server, _ = start_server(_providers(view), write_token=TOKEN, writes_enabled=True)

    async def body(ctx: Any) -> None:
        http_client, ClientSession, url = ctx
        headers = {"Authorization": f"Bearer {TOKEN}"}
        async with (
            http_client(url, headers=headers) as (r, w, _),
            ClientSession(r, w) as session,
        ):
            await session.initialize()
            call = await session.call_tool(
                "create_object",
                {
                    "object_type": "RAISED_BED",
                    "x": -400.0,
                    "y": -400.0,
                    "width": 200.0,
                    "height": 100.0,
                },
            )
            body.result = call.structuredContent  # type: ignore[attr-defined]

    try:
        _run(server, body, qtbot)
    finally:
        server.stop()

    created = body.result  # type: ignore[attr-defined]
    item = scene.find_item_by_id(UUID(created["item_id"]))
    assert item is not None
    rect = scene_frame_rect(item)
    # The whole object lies inside the canvas after the clamp.
    assert rect.left() >= canvas_rect.left() - 0.01
    assert rect.top() >= canvas_rect.top() - 0.01
    assert rect.right() <= canvas_rect.right() + 0.01
    assert rect.bottom() <= canvas_rect.bottom() + 0.01
    # The returned position reflects the clamped object.
    assert created["x"] > 0

    # One undoable step.
    assert view.command_manager.can_undo
    view.command_manager.undo()
    assert scene.find_item_by_id(UUID(created["item_id"])) is None


def test_move_object_is_clamped_to_the_canvas(canvas: Any, qtbot: Any) -> None:
    """issue #380: a move that would strand an object is trimmed to the edge."""
    view = canvas
    scene = view.scene()
    circle = CircleItem(200, 200, 30, object_type=ObjectType.TREE)
    scene.addItem(circle)
    item_id = str(circle.item_id)

    server, _ = start_server(_providers(view), write_token=TOKEN, writes_enabled=True)

    async def body(ctx: Any) -> None:
        http_client, ClientSession, url = ctx
        headers = {"Authorization": f"Bearer {TOKEN}"}
        async with (
            http_client(url, headers=headers) as (r, w, _),
            ClientSession(r, w) as session,
        ):
            await session.initialize()
            # A huge negative offset would put the plant far off-plan.
            call = await session.call_tool(
                "move_object", {"item_id": item_id, "dx": -5000.0, "dy": -5000.0}
            )
            body.result = call.structuredContent  # type: ignore[attr-defined]

    try:
        _run(server, body, qtbot)
    finally:
        server.stop()

    rect = scene_frame_rect(circle)
    canvas_rect = scene.canvas_rect
    assert rect.left() >= canvas_rect.left() - 0.01
    assert rect.top() >= canvas_rect.top() - 0.01
    # Exactly one undo step (no reparent happened).
    moved = body.result  # type: ignore[attr-defined]
    assert moved["bed_membership_changed"] is False
    assert view.command_manager.can_undo
    view.command_manager.undo()


def test_move_object_ignores_the_spacing_ring_at_the_canvas_edge(
    canvas: Any, qtbot: Any
) -> None:
    """A plant's spacing ring never holds it back from the plan edge (PF-CAN-80)."""
    view = canvas
    scene = view.scene()
    circle = CircleItem(200, 200, 30, object_type=ObjectType.TREE)
    circle.metadata["plant_species"] = {"max_spread_cm": 800}
    scene.addItem(circle)
    scene.set_spacing_circles_visible(True)
    item_id = str(circle.item_id)

    server, _ = start_server(_providers(view), write_token=TOKEN, writes_enabled=True)

    async def body(ctx: Any) -> None:
        http_client, ClientSession, url = ctx
        headers = {"Authorization": f"Bearer {TOKEN}"}
        async with (
            http_client(url, headers=headers) as (r, w, _),
            ClientSession(r, w) as session,
        ):
            await session.initialize()
            # Body flush to the left edge; the 800 cm ring crosses it.
            await session.call_tool(
                "move_object", {"item_id": item_id, "dx": -170.0, "dy": 0.0}
            )

    try:
        _run(server, body, qtbot)
    finally:
        server.stop()

    assert scene_frame_rect(circle).left() == pytest.approx(
        scene.canvas_rect.left(), abs=0.01
    )


def test_move_fully_clamped_away_is_refused_without_an_undo_step(
    canvas: Any, qtbot: Any
) -> None:
    """issue #380 review: a move the clamp erases is a no-op, not a dead undo step.

    Pushing the object further off the edge it already touches must refuse, not
    execute a MoveItemsCommand that changes nothing but adds a Ctrl+Z that
    visibly does nothing.
    """
    view = canvas
    scene = view.scene()
    canvas_rect = scene.canvas_rect
    # Flush against the top edge: centre y at the circle's radius.
    radius = 30.0
    circle = CircleItem(
        canvas_rect.width() / 2.0,
        radius,
        radius,
        object_type=ObjectType.TREE,
    )
    scene.addItem(circle)
    item_id = str(circle.item_id)
    # One real move first, so a pushed step would be visible.
    server, _ = start_server(_providers(view), write_token=TOKEN, writes_enabled=True)

    async def body(ctx: Any) -> None:
        http_client, ClientSession, url = ctx
        headers = {"Authorization": f"Bearer {TOKEN}"}
        async with (
            http_client(url, headers=headers) as (r, w, _),
            ClientSession(r, w) as session,
        ):
            await session.initialize()
            await session.call_tool(
                "move_object", {"item_id": item_id, "dx": 10.0, "dy": 0.0}
            )
            depth_before = (await session.call_tool("get_history", {})).structuredContent
            body.depth_before = depth_before  # type: ignore[attr-defined]
            # Now try to move further off the SAME edge: fully clamped away.
            call = await session.call_tool(
                "move_object", {"item_id": item_id, "dx": 0.0, "dy": -500.0}
            )
            body.refused = call.isError  # type: ignore[attr-defined]
            body.depth_after = (  # type: ignore[attr-defined]
                await session.call_tool("get_history", {})
            ).structuredContent

    try:
        _run(server, body, qtbot)
    finally:
        server.stop()

    assert body.refused is True  # type: ignore[attr-defined]
    assert (
        body.depth_after["undo_depth"]  # type: ignore[attr-defined]
        == body.depth_before["undo_depth"]  # type: ignore[attr-defined]
    ), "a fully-clamped-away move must not push an undo step"


def test_zero_delta_move_is_still_allowed(canvas: Any, qtbot: Any) -> None:
    """A requested delta of exactly zero is a legal no-op, not a refusal.

    It is the documented way a caller re-reads an object's current centre (and
    an existing badge test relies on it). The clamp-erased refusal must fire only
    when the REQUEST was non-zero, or this call breaks (issue #380 review fix:
    the first version of that guard was too broad and did exactly that).
    """
    view = canvas
    scene = view.scene()
    canvas_rect = scene.canvas_rect
    # Place it flush at the top edge, where a clamp would erase any upward move.
    circle = CircleItem(
        canvas_rect.width() / 2.0, 30.0, 30.0, object_type=ObjectType.TREE
    )
    scene.addItem(circle)
    item_id = str(circle.item_id)

    server, _ = start_server(_providers(view), write_token=TOKEN, writes_enabled=True)

    async def body(ctx: Any) -> None:
        http_client, ClientSession, url = ctx
        headers = {"Authorization": f"Bearer {TOKEN}"}
        async with (
            http_client(url, headers=headers) as (r, w, _),
            ClientSession(r, w) as session,
        ):
            await session.initialize()
            call = await session.call_tool(
                "move_object", {"item_id": item_id, "dx": 0.0, "dy": 0.0}
            )
            body.refused = call.isError  # type: ignore[attr-defined]
            body.result = call.structuredContent  # type: ignore[attr-defined]

    try:
        _run(server, body, qtbot)
    finally:
        server.stop()

    assert body.refused is False  # type: ignore[attr-defined]
    # Reported centre is the read-layer centre, as before.
    assert body.result["item_id"] == item_id  # type: ignore[attr-defined]


def test_off_plan_object_is_flagged_and_diagnosed(canvas: Any, qtbot: Any) -> None:
    """issue #380: a legacy off-plan object is discoverable, not invisible."""
    view = canvas
    scene = view.scene()
    # A pre-existing object placed entirely off-plan (e.g. from an older file).
    stranded = CircleItem(-500, -500, 30, object_type=ObjectType.TREE)
    scene.addItem(stranded)
    stranded_id = str(stranded.item_id)

    server, _ = start_server(_providers(view))

    async def body(ctx: Any) -> None:
        http_client, ClientSession, url = ctx
        async with (
            http_client(url) as (r, w, _),
            ClientSession(r, w) as session,
        ):
            await session.initialize()
            listed = await session.call_tool("list_objects", {})
            body.refs = listed.structuredContent["result"]  # type: ignore[attr-defined]
            diags = await session.call_tool(
                "get_diagnostics", {"kind": "outside_canvas"}
            )
            body.diags = diags.structuredContent["result"]  # type: ignore[attr-defined]

    try:
        _run(server, body, qtbot)
    finally:
        server.stop()

    flagged = {o["item_id"]: o["outside_canvas"] for o in body.refs}  # type: ignore[attr-defined]
    assert flagged[stranded_id] is True
    diags = body.diags  # type: ignore[attr-defined]
    entries = diags if isinstance(diags, list) else (diags.get("diagnostics") or [])
    kinds = [d["kind"] for d in entries if isinstance(d, dict)]
    assert "outside_canvas" in kinds


def test_absurd_position_is_still_refused(canvas: Any, qtbot: Any) -> None:
    """issue #380: clamping keeps the gross-input guard — 1e9 is refused."""
    view = canvas
    scene = view.scene()
    before = len([i for i in scene.items() if i.parentItem() is None])

    server, _ = start_server(_providers(view), write_token=TOKEN, writes_enabled=True)

    async def body(ctx: Any) -> None:
        http_client, ClientSession, url = ctx
        headers = {"Authorization": f"Bearer {TOKEN}"}
        async with (
            http_client(url, headers=headers) as (r, w, _),
            ClientSession(r, w) as session,
        ):
            await session.initialize()
            call = await session.call_tool(
                "create_object",
                {
                    "object_type": "RAISED_BED",
                    "x": 1e9,
                    "y": 1e9,
                    "width": 200.0,
                    "height": 100.0,
                },
            )
            body.result = call  # type: ignore[attr-defined]

    try:
        _run(server, body, qtbot)
    finally:
        server.stop()

    assert body.result.isError  # type: ignore[attr-defined]
    after = len([i for i in scene.items() if i.parentItem() is None])
    assert after == before
    assert view.command_manager.can_undo is False


def test_clamped_house_create_and_position_are_one_undo_step_each(
    canvas: Any, qtbot: Any
) -> None:
    """issue #380 review: pin undo depth for the group (HOUSE + ridge) and absolute paths.

    The earlier clamp tests only asserted ``can_undo``; a clamp that split the
    HOUSE and its ridge into two steps, or a ``set_object_position`` that pushed
    an extra step, would have passed them.
    """
    from uuid import UUID

    view = canvas
    scene = view.scene()
    canvas_rect = scene.canvas_rect
    depth0 = view.command_manager.undo_depth

    server, _ = start_server(_providers(view), write_token=TOKEN, writes_enabled=True)

    async def body(ctx: Any) -> None:
        http_client, ClientSession, url = ctx
        headers = {"Authorization": f"Bearer {TOKEN}"}
        async with (
            http_client(url, headers=headers) as (r, w, _),
            ClientSession(r, w) as session,
        ):
            await session.initialize()
            house = await session.call_tool(
                "create_object",
                {
                    "object_type": "HOUSE",
                    "points": [[-500, -500], [-100, -500], [-100, -300], [-500, -300]],
                },
            )
            body.house = house.structuredContent  # type: ignore[attr-defined]
            history = await session.call_tool("get_history", {})
            body.depth_after_create = history.structuredContent["undo_depth"]  # type: ignore[attr-defined]
            circle = await session.call_tool(
                "create_object",
                {"object_type": "TREE", "x": 300.0, "y": 300.0, "radius": 30.0},
            )
            body.circle = circle.structuredContent  # type: ignore[attr-defined]
            moved = await session.call_tool(
                "set_object_position",
                {"item_id": body.circle["item_id"], "x": -3000.0, "y": -2000.0},  # type: ignore[attr-defined]
            )
            body.position_refused = moved.isError  # type: ignore[attr-defined]
            history = await session.call_tool("get_history", {})
            body.depth_after_position = history.structuredContent["undo_depth"]  # type: ignore[attr-defined]

    try:
        _run(server, body, qtbot)
    finally:
        server.stop()

    assert body.position_refused is False  # type: ignore[attr-defined]
    # HOUSE + its ridge are ONE step; the tree create is one; the position is one.
    assert body.depth_after_create == depth0 + 1  # type: ignore[attr-defined]
    assert body.depth_after_position == depth0 + 3  # type: ignore[attr-defined]

    house = scene.find_item_by_id(UUID(body.house["item_id"]))  # type: ignore[attr-defined]
    assert house is not None
    for item in scene.items():
        if item.parentItem() is None and item.sceneBoundingRect().width() < 1e6:
            if getattr(item, "item_id", None) is None:
                continue
            rect = scene_frame_rect(item)
            assert rect.left() >= canvas_rect.left() - 0.01
            assert rect.top() >= canvas_rect.top() - 0.01
    tree = scene.find_item_by_id(UUID(body.circle["item_id"]))  # type: ignore[attr-defined]
    assert tree is not None
    assert scene_frame_rect(tree).left() >= canvas_rect.left() - 0.01
    assert scene_frame_rect(tree).top() >= canvas_rect.top() - 0.01


def test_set_object_height_over_the_real_transport(canvas: Any, qtbot: Any) -> None:
    """The write tool over the real MCP, on a plan with one house."""
    view = canvas
    scene = view.scene()
    app = _APP_BY_VIEW[id(view)]
    manager = app._project_manager
    scene.addItem(RectangleItem(306, 919, 3009, 2507, ObjectType.HOUSE, "House",
                                layer_id=scene.layers[0].id))
    manager.mark_clean()
    house = next(o for o in manager.snapshot_dict(scene)["objects"] if o.get("object_type") == "HOUSE")
    hid = house["item_id"]
    assert not (house.get("metadata") or {}).get("object_height_cm")
    stack = view.command_manager

    server, _ = start_server(_providers(view), write_token=TOKEN, writes_enabled=True)
    out: dict[str, Any] = {}

    async def body(ctx: Any) -> None:
        http_client, ClientSession, url = ctx
        async with (
            http_client(url, headers={"Authorization": f"Bearer {TOKEN}"}) as (r, w, _),
            ClientSession(r, w) as session,
        ):
            await session.initialize()

            async def call(name: str, args: dict[str, Any]) -> Any:
                res = await session.call_tool(name, args)
                sc = res.structuredContent
                return res.isError, (sc["result"] if sc and set(sc) == {"result"} else sc)

            out["before"] = (await call("get_object_height", {"item_id": hid}))[1]
            out["set"] = await call("set_object_height", {"item_id": hid, "height_cm": 520})
            out["after"] = (await call("get_object_height", {"item_id": hid}))[1]
            out["again"] = await call("set_object_height", {"item_id": hid, "height_cm": 520})
            out["bad"] = [await call("set_object_height", {"item_id": hid, "height_cm": v})
                          for v in (0, -5, 99999)]
            out["unknown"] = await call(
                "set_object_height", {"item_id": "00000000-0000-0000-0000-000000000000", "height_cm": 10})
            # StrictFloat | StrictInt: a bool or a numeric string is refused, not coerced to 1 / 12
            out["strict"] = [await call("set_object_height", {"item_id": hid, "height_cm": v})
                             for v in (True, "12")]
            out["undo"] = await call("undo", {})
            out["undone"] = (await call("get_object_height", {"item_id": hid}))[1]
            out["redo"] = await call("redo", {})
            out["redone"] = (await call("get_object_height", {"item_id": hid}))[1]
            out["clear"] = await call("set_object_height", {"item_id": hid, "height_cm": None})
            out["cleared"] = (await call("get_object_height", {"item_id": hid}))[1]

    dirty_before = manager.is_dirty
    try:
        _run(server, body, qtbot)
    finally:
        server.stop()

    assert out["before"]["source"] == "default" and out["before"]["height_cm"] == 450.0
    is_err, res = out["set"]
    assert not is_err
    assert res["changed"] is True and res["explicit_height_cm"] == 520.0
    assert res["previous_explicit_height_cm"] is None
    assert res["height_cm"] == 520.0 and res["source"] == "custom"
    assert out["after"]["height_cm"] == 520.0 and out["after"]["source"] == "custom"
    # Idempotent: the same value is not a second undo step.
    assert out["again"][1]["changed"] is False and out["again"][1]["undo_description"] is None
    assert all(is_err for is_err, _ in out["bad"])
    assert out["unknown"][0] is True
    assert all(is_err for is_err, _ in out["strict"])
    # One undo restores the previous resolved height; one redo reapplies it.
    assert out["undone"]["height_cm"] == 450.0 and out["undone"]["source"] == "default"
    assert out["redone"]["height_cm"] == 520.0 and out["redone"]["source"] == "custom"
    assert out["clear"][1]["explicit_height_cm"] is None
    assert out["clear"][1]["previous_explicit_height_cm"] == 520.0
    assert out["cleared"]["source"] == "default" and out["cleared"]["height_cm"] == 450.0
    assert dirty_before is False
    assert manager.is_dirty is True
    assert stack.can_undo


def _curve_item(kind: str, layer_id: Any) -> Any:
    """One real curve or construction item for the #1131 transport matrix."""
    from open_garden_planner.ui.canvas.items.construction_item import (
        ConstructionCircleItem,
        ConstructionLineItem,
    )

    if kind == "arc":
        return ArcItem(
            QPointF(300.0, 300.0), 60.0, 0.0, 90.0, name="curve", layer_id=layer_id
        )
    if kind == "bezier":
        return BezierItem(
            [QPointF(500.0, 300.0), QPointF(700.0, 300.0)],
            [QPointF(560.0, 240.0), QPointF(640.0, 360.0)],
            [QPointF(540.0, 240.0), QPointF(660.0, 360.0)],
            name="curve",
            layer_id=layer_id,
        )
    if kind == "construction_line":
        return ConstructionLineItem(QPointF(100.0, 100.0), QPointF(200.0, 200.0))
    return ConstructionCircleItem(400.0, 400.0, 50.0)


def _result_text(result: Any) -> str:
    if result.isError:
        return result.content[0].text
    return json.dumps(result.structuredContent)


@pytest.mark.parametrize(
    "kind", ["arc", "bezier", "construction_line", "construction_circle"]
)
def test_pre_package_2_tools_address_curves_over_mcp(
    canvas: Any, qtbot: Any, kind: str
) -> None:
    """#1131: every pre-package-2 tool resolves curve/construction ids over the real MCP client.

    Supported writes succeed as one undo step; a refused edit names the resolved kind,
    never "No object with id", and leaves the undo stack untouched. Construction helpers
    carry no layer, so layer/arrange calls refuse with that reason.
    """
    from open_garden_planner.models.layer import Layer

    view = canvas
    scene = view.scene()
    # A second item on the layer gives arrange_object something to reorder.
    scene.addItem(RectangleItem(0.0, 0.0, 50.0, 50.0, layer_id=scene.active_layer.id))
    item = _curve_item(kind, scene.active_layer.id)
    scene.addItem(item)
    item_id = str(item.item_id)
    extra = Layer(name="Extra")
    scene.add_layer(extra)
    server, _ = start_server(_providers(view), write_token=TOKEN, writes_enabled=True)
    out: dict[str, Any] = {}

    async def body(ctx: Any) -> None:
        http_client, ClientSession, url = ctx
        async with (
            http_client(url, headers={"Authorization": f"Bearer {TOKEN}"}) as (r, w, _),
            ClientSession(r, w) as session,
        ):
            await session.initialize()

            async def call(name: str, args: dict[str, Any]) -> Any:
                return await session.call_tool(name, args)

            async def depth() -> int:
                res = await call("get_history", {})
                return int(res.structuredContent["undo_depth"])

            start = await depth()
            for name, args in (
                ("move_object", {"item_id": item_id, "dx": 10.0, "dy": 5.0}),
                ("set_object_position", {"item_id": item_id, "x": 450.0, "y": 350.0}),
            ):
                res = await call(name, args)
                out[name] = (res.isError, _result_text(res), await depth() - start)
                assert not res.isError, out[name]
                undone = await call("undo", {})
                assert not undone.isError
                assert await depth() == start

            res = await call("list_object_properties", {"item_id": item_id})
            out["list_object_properties"] = (
                res.isError, _result_text(res), await depth() - start
            )
            assert not res.isError
            assert out["list_object_properties"][2] == 0

            has_layer = kind in ("arc", "bezier")
            res = await call(
                "set_object_layer", {"item_id": item_id, "layer_id": str(extra.id)}
            )
            out["set_object_layer"] = (res.isError, _result_text(res), await depth() - start)
            if has_layer:
                assert not res.isError, out["set_object_layer"]
                assert await depth() == start + 1
                assert not (await call("undo", {})).isError
                assert await depth() == start
            else:
                assert res.isError and "no layer" in out["set_object_layer"][1]
                assert await depth() == start

            res = await call(
                "arrange_object", {"item_id": item_id, "action": "bring_to_front"}
            )
            out["arrange_object"] = (res.isError, _result_text(res), await depth() - start)
            if has_layer:
                # Curves are arrangeable; a layering no-op is still an addressed item,
                # never the pre-#1131 "No object with id".
                if res.isError:
                    assert "nothing to change" in out["arrange_object"][1]
                    assert await depth() == start
                else:
                    assert await depth() == start + 1
                    assert not (await call("undo", {})).isError
                    assert await depth() == start
            else:
                assert res.isError and "no layer" in out["arrange_object"][1]
                assert await depth() == start

            refusals = (
                ("resize_object",
                 {"item_id": item_id, "width": 100.0, "height": 100.0, "radius": None}),
                ("rotate_object",
                 {"item_id": item_id, "angle": 45.0, "relative": False}),
                ("set_vertex",
                 {"item_id": item_id, "index": 0, "x": 10.0, "y": 10.0}),
                ("add_vertex",
                 {"item_id": item_id, "index": 0, "x": 10.0, "y": 10.0}),
                ("delete_vertex", {"item_id": item_id, "index": 0}),
                ("set_object_properties",
                 {"item_ids": [item_id], "properties": {"fill_color": "#FF0000"}}),
                ("change_object_type",
                 {"item_ids": [item_id], "object_type": "GARDEN_BED"}),
                ("set_object_height", {"item_id": item_id, "height_cm": 100.0}),
            )
            for name, args in refusals:
                res = await call(name, args)
                text = _result_text(res)
                out[name] = (res.isError, text, await depth() - start)
                assert res.isError, (name, text)
                assert "No object with id" not in text, (name, text)
                assert await depth() == start, (name, text)
                if name in (
                    "resize_object", "rotate_object", "set_vertex", "add_vertex",
                    "delete_vertex", "set_object_properties", "change_object_type",
                ):
                    assert kind in text, (name, text)
                if kind in ("construction_line", "construction_circle") and name in (
                    "set_vertex", "add_vertex", "delete_vertex",
                ):
                    assert "resize_object" not in text, (name, text)
            if has_layer:
                # A locked curve must hear its permanent kind restriction, not "unlock
                # it first": unlocking cannot make a rotate/resize possible (#1131).
                locked = await call("lock_object_position", {"item_id": item_id})
                out["lock_curve"] = (
                    locked.isError, _result_text(locked), await depth() - start
                )
                assert not locked.isError, out["lock_curve"]
                for name, args in (
                    ("resize_object",
                     {"item_id": item_id, "width": 100.0, "height": 100.0, "radius": None}),
                    ("rotate_object",
                     {"item_id": item_id, "angle": 45.0, "relative": False}),
                    ("set_vertex",
                     {"item_id": item_id, "index": 0, "x": 10.0, "y": 10.0}),
                    ("add_vertex",
                     {"item_id": item_id, "index": 0, "x": 10.0, "y": 10.0}),
                    ("delete_vertex", {"item_id": item_id, "index": 0}),
                ):
                    res = await call(name, args)
                    text = _result_text(res)
                    assert res.isError, (name, text)
                    assert kind in text and "unlock" not in text.lower(), (name, text)
                    assert "set_curve_geometry" in text, (name, text)
                unlocked = await call("unlock_object_position", {"item_id": item_id})
                assert not unlocked.isError
                assert not (await call("undo", {})).isError
                assert not (await call("undo", {})).isError
                assert await depth() == start
            body.out = out  # type: ignore[attr-defined]

    try:
        _run(server, body, qtbot)
    finally:
        server.stop()
    out = body.out  # type: ignore[attr-defined]
    assert out["move_object"][2] == 1
    assert out["set_object_position"][2] == 1


def test_a_mulch_polygon_is_created_recoloured_undone_and_redone_over_mcp(
    canvas: Any, qtbot: Any
) -> None:
    """#1046: create_object makes a MULCH polygon, set_object_properties recolours it,
    undo and redo walk both steps back and forth, and a flat polygon is refused."""
    from uuid import UUID

    view = canvas
    scene = view.scene()
    server, _ = start_server(_providers(view), write_token=TOKEN, writes_enabled=True)
    points = [[200.0, 100.0], [500.0, 100.0], [500.0, 400.0], [200.0, 400.0]]
    seen: dict[str, Any] = {}

    async def body(ctx: Any) -> None:
        http_client, ClientSession, url = ctx
        headers = {"Authorization": f"Bearer {TOKEN}"}
        async with (
            http_client(url, headers=headers) as (r, w, _),
            ClientSession(r, w) as session,
        ):
            await session.initialize()
            seen["history_before"] = (await session.call_tool("get_history", {})).structuredContent
            flat = await session.call_tool(
                "create_object",
                {"object_type": "MULCH", "points": [[0.0, 100.0], [50.0, 100.0], [90.0, 100.0]]},
            )
            seen["flat"] = (flat.isError, str(flat.content))
            seen["history_after_flat"] = (await session.call_tool("get_history", {})).structuredContent
            seen["mulch_after_flat"] = (
                await session.call_tool("list_objects", {"type": "MULCH"})
            ).structuredContent["result"]
            made = await session.call_tool(
                "create_object", {"object_type": "MULCH", "points": points}
            )
            seen["made"] = made.structuredContent
            item_id = made.structuredContent["item_id"]
            seen["recolour"] = (await session.call_tool(
                "set_object_properties",
                {"item_ids": [item_id], "properties": {"fill_color": "#3a3027"}},
            )).structuredContent
            seen["depth_after_recolour"] = (
                await session.call_tool("get_history", {})
            ).structuredContent["undo_depth"]
            seen["undo"] = (await session.call_tool("undo", {})).structuredContent
            seen["history_after_undo"] = (await session.call_tool("get_history", {})).structuredContent
            seen["redo"] = (await session.call_tool("redo", {})).structuredContent
            seen["history_after_redo"] = (await session.call_tool("get_history", {})).structuredContent

    try:
        _run(server, body, qtbot)
    finally:
        server.stop()

    assert seen["flat"][0], "a polygon with no area must be refused"
    assert "no area" in seen["flat"][1]
    # the refusal left the document and the history exactly as they were (2nd review)
    assert seen["history_after_flat"] == seen["history_before"]
    assert seen["mulch_after_flat"] == []
    # both history calls really ran, and each moved exactly one step
    assert seen["undo"]["action"] == "undo" and seen["undo"]["can_redo"] is True
    assert seen["redo"]["action"] == "redo" and seen["redo"]["can_undo"] is True
    assert seen["history_after_undo"]["undo_depth"] == seen["depth_after_recolour"] - 1
    assert seen["history_after_redo"]["undo_depth"] == seen["depth_after_recolour"]
    item = scene.find_item_by_id(UUID(seen["made"]["item_id"]))
    assert item is not None and item.object_type is ObjectType.MULCH
    from PyQt6.QtGui import QColor

    assert QColor(item.fill_color).name() == "#3a3027"  # the redo put the recolour back
    view.command_manager.undo()
    assert QColor(item.fill_color).name() == "#7a5234"  # undo of the recolour: the bark default
    view.command_manager.undo()
    assert scene.find_item_by_id(UUID(seen["made"]["item_id"])) is None
