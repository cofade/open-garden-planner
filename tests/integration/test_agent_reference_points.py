"""``create_reference_point`` / ``edit_reference_point`` end to end (#826 group A).

The Reference Point tool and its editor run the same operations as the MCP tools, one
undo step each. The tools are driven through a real MCP client over the app's own
provider graph; the GUI side places and edits through the real functions with the
dialog's answer stubbed.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

import pytest
from PyQt6.QtCore import QPointF
from PyQt6.QtWidgets import QMessageBox

from open_garden_planner.app.application import GardenPlannerApp
from open_garden_planner.app.settings import get_settings
from open_garden_planner.core import reference_points as ref
from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.ui import reference_points
from open_garden_planner.ui.canvas.items import RectangleItem
from tests.agent_api_helpers import start_server
from tests.integration.test_agent_api_writes import TOKEN, _run


@pytest.fixture
def window(qtbot: Any, monkeypatch: pytest.MonkeyPatch) -> Any:
    get_settings().show_welcome_on_startup = False
    monkeypatch.setattr(QMessageBox, "question",
                        lambda *_a, **_k: QMessageBox.StandardButton.Discard)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        yield win
    finally:
        win._stop_agent_api()


def _outline(window: GardenPlannerApp) -> RectangleItem:
    shape = RectangleItem(100, 100, 400, 200, object_type=ObjectType.GENERIC_RECTANGLE)
    window.canvas_scene.addItem(shape)
    return shape


def test_reference_points_over_mcp_are_one_undo_step_each(
    window: GardenPlannerApp, qtbot: Any
) -> None:
    shape = _outline(window)
    manager = window.canvas_view.command_manager
    depth = manager.undo_depth
    server, _ = start_server(window._agent_host.build_dispatcher(), write_token=TOKEN,
                             writes_enabled=True)
    calls: dict[str, Any] = {}

    async def body(ctx: Any) -> None:
        http_client, ClientSession, url = ctx
        async with (
            http_client(url, headers={"Authorization": f"Bearer {TOKEN}"}) as (r, w, _),
            ClientSession(r, w) as session,
        ):
            await session.initialize()
            created = await session.call_tool(
                "create_reference_point", {"x": 300.0, "y": 130.0, "name": "Stake A"})
            calls["created"] = created
            item_id = created.structuredContent["item_id"]
            calls["edited"] = await session.call_tool(
                "edit_reference_point",
                {"item_id": item_id, "parent_id": str(shape.item_id), "on_contour": True})
            calls["read"] = await session.call_tool("get_object", {"item_id": item_id})
            calls["again"] = await session.call_tool(
                "edit_reference_point", {"item_id": item_id, "on_contour": True})
            calls["undone"] = await session.call_tool("undo", {})

    try:
        _run(server, body, qtbot)
    finally:
        server.stop()

    created = calls["created"].structuredContent
    assert (created["x"], created["y"], created["parent_id"]) == (300.0, 130.0, None)
    edited = calls["edited"].structuredContent
    assert (edited["x"], edited["y"]) == (300.0, 100.0), "moved onto the nearest edge"
    assert edited["parent_id"] == str(shape.item_id)
    detail = calls["read"].structuredContent
    metadata = detail.get("result", detail)["metadata"]   # a union is wrapped in "result"
    assert metadata[ref.PARENT_ID] == str(shape.item_id) and metadata[ref.ON_CONTOUR] is True
    again = calls["again"]
    assert again.isError and "nothing to change" in again.content[0].text
    point = window.canvas_scene.find_item_by_id(UUID(created["item_id"]))
    assert ref.parent_id(point.metadata) is None and point.pos() == QPointF(300, 130)
    assert manager.undo_depth == depth + 1


def test_the_tool_and_the_editor_run_the_operations(
    window: GardenPlannerApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The GUI's place and edit go through ``create_reference_point`` and
    ``edit_reference_point``: one step each, and a refusal is shown, never raised."""
    from open_garden_planner.ui.operations import geometry

    ran: list[str] = []
    for name in ("create_reference_point", "edit_reference_point"):
        real = getattr(geometry, name)
        monkeypatch.setattr(geometry, name,
                            lambda ctx, _real=real, _name=name, **kw: (ran.append(_name),
                                                                       _real(ctx, **kw))[1])
    shape = _outline(window)
    view, manager = window.canvas_view, window.canvas_view.command_manager
    depth = manager.undo_depth
    answer = reference_points.PointProperties(name="Post", parent_id=shape.item_id,
                                              on_contour=True)
    monkeypatch.setattr(reference_points, "point_dialog", lambda *_a: answer)

    assert reference_points.place_reference_point(view, QPointF(300, 104))
    point = next(item for item in window.canvas_scene.items() if ref.is_reference_point(item))
    assert point.pos() == QPointF(300, 100) and point.isSelected()

    monkeypatch.setattr(reference_points, "point_dialog",
                        lambda *_a: reference_points.PointProperties(name="Post B"))
    reference_points.edit_reference_point(point)
    assert point.name == "Post B" and ref.parent_id(point.metadata) is None
    assert ran == ["create_reference_point", "edit_reference_point"]
    assert manager.undo_depth == depth + 2

    # OK without a change pushes nothing and says nothing.
    monkeypatch.setattr(reference_points, "point_dialog",
                        lambda *_a: reference_points.PointProperties.from_item(point))
    reference_points.edit_reference_point(point)
    assert manager.undo_depth == depth + 2

    for layer in window.canvas_scene.layers:
        layer.locked = True
    assert not reference_points.place_reference_point(view, QPointF(50, 50))
    assert manager.undo_depth == depth + 2


def test_the_tool_and_the_editor_refuse_before_their_dialog(
    window: GardenPlannerApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    """#826 review: a place too far outside the plan and a point in a scaled group are
    refused before the dialog opens, each with its own status text."""
    from open_garden_planner.ui.canvas.items import GroupItem, ReferencePointItem

    view = window.canvas_view
    messages: list[str] = []
    monkeypatch.setattr(view, "set_status_message", lambda text, *_a: messages.append(text))

    def no_dialog(*_args: Any) -> None:
        raise AssertionError("the dialog must not open")

    monkeypatch.setattr(reference_points, "point_dialog", no_dialog)
    far = window.canvas_scene.canvas_rect.width() * 3
    assert not reference_points.place_reference_point(view, QPointF(far, 10))
    assert messages[-1] == "The position is too far outside the plan."

    point = ReferencePointItem(50, 50, 3, name="In group",
                                metadata=ref.build_metadata())
    other = RectangleItem(80, 80, 40, 40, object_type=ObjectType.GENERIC_RECTANGLE)
    for item in (point, other):
        window.canvas_scene.addItem(item)
    group = GroupItem()
    window.canvas_scene.addItem(group)
    for item in (point, other):
        group.addToGroup(item)
    group.setScale(2.0)
    depth = view.command_manager.undo_depth
    reference_points.edit_reference_point(point)
    assert messages[-1] == "This reference point is in a scaled or sheared group; edit the group instead."
    assert view.command_manager.undo_depth == depth
