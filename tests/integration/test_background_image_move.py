"""Moving a background image: the GUI and the tool are one operation (#1170).

The arrow-key nudge and a mouse drag of a lone image must leave the SAME saved position as
``move_background_image`` with the same displacement (``to_dict()`` equal), and each is ONE
undo step. The mouse drag keeps its live preview and commits through the operation, so a
lone image drag has no second write path.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from PyQt6.QtCore import QPointF, Qt
from PyQt6.QtGui import QColor, QImage, QKeyEvent

from open_garden_planner.app.application import GardenPlannerApp
from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.ui.canvas.items import BackgroundImageItem, RectangleItem
from open_garden_planner.ui.operations import plan_setup
from tests.agent_api_helpers import start_server
from tests.integration.test_agent_api_writes import TOKEN, _run


@pytest.fixture
def window(qtbot: Any, monkeypatch: pytest.MonkeyPatch) -> GardenPlannerApp:
    from PyQt6.QtWidgets import QMessageBox

    monkeypatch.setattr(
        QMessageBox, "question", lambda *_a, **_k: QMessageBox.StandardButton.Discard
    )
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    return win


@pytest.fixture
def png(tmp_path: Path) -> Path:
    path = tmp_path / "site.png"
    image = QImage(200, 100, QImage.Format.Format_RGB32)
    image.fill(QColor("green"))
    assert image.save(str(path))
    return path


def _import(window: GardenPlannerApp, png: Path) -> BackgroundImageItem:
    result = plan_setup.import_background_image(
        window.canvas_view.operation_context, file_path=str(png)
    )
    image_id = result["details"]["image"]["image_id"]
    return plan_setup.resolve_image(window.canvas_view.operation_context, image_id)


def _nudge(window: GardenPlannerApp) -> None:
    window.canvas_view._move_selected_items(
        QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_Right, Qt.KeyboardModifier.NoModifier)
    )


def _move_over_mcp(
    window: GardenPlannerApp, qtbot: Any, image_id: str, dx: float, dy: float
) -> Any:
    """Call the real ``move_background_image`` tool through a live MCP client."""
    server, _ = start_server(
        window._agent_host.build_dispatcher(), write_token=TOKEN, writes_enabled=True
    )
    out: dict[str, Any] = {}

    async def body(ctx: Any) -> None:
        http_client, ClientSession, url = ctx
        async with (
            http_client(url, headers={"Authorization": f"Bearer {TOKEN}"}) as (r, w, _),
            ClientSession(r, w) as session,
        ):
            await session.initialize()
            out["result"] = await session.call_tool(
                "move_background_image", {"image_id": image_id, "dx": dx, "dy": dy}
            )

    try:
        _run(server, body, qtbot)
    finally:
        server.stop()
    return out["result"]


def test_a_nudge_and_the_tool_save_the_same_position(window: GardenPlannerApp, png: Path) -> None:
    item = _import(window, png)
    before = item.to_dict()
    before_pos = QPointF(item.pos())
    window.canvas_scene.clearSelection()
    item.setSelected(True)
    depth = window.canvas_view.command_manager.undo_depth

    _nudge(window)

    delta = QPointF(item.pos()) - before_pos
    assert delta.x() == window.canvas_view.grid_size and delta.y() == 0.0
    nudged = item.to_dict()
    assert window.canvas_view.command_manager.undo_depth == depth + 1
    window.canvas_view.command_manager.undo()
    assert item.to_dict() == before

    plan_setup.move_background_image(
        window.canvas_view.operation_context,
        image_id=str(item.image_id),
        dx=delta.x(),
        dy=delta.y(),
    )

    assert item.to_dict() == nudged, "the tool and the nudge save the same position"
    assert window.canvas_view.command_manager.undo_depth == depth + 1
    window.canvas_view.command_manager.undo()
    assert item.to_dict() == before


def test_a_mouse_drag_commits_through_the_operation(
    window: GardenPlannerApp, qtbot: Any, png: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    item = _import(window, png)
    calls: list[dict[str, Any]] = []
    monkeypatch.setattr(
        plan_setup,
        "move_background_image",
        lambda _ctx, **params: calls.append(params) or {},
    )
    view = window.canvas_view
    view.set_zoom(1.0)
    view.resize(1200, 900)
    view.show()
    qtbot.waitExposed(view)
    view.centerOn(item.sceneBoundingRect().center())
    start = item.mapToScene(item.boundingRect().center())
    finish = start + QPointF(40.0, 20.0)
    viewport = view.viewport()
    before = QPointF(item.pos())

    qtbot.mousePress(viewport, Qt.MouseButton.LeftButton, pos=view.mapFromScene(start))
    qtbot.mouseMove(viewport, view.mapFromScene(finish))
    qtbot.mouseRelease(viewport, Qt.MouseButton.LeftButton, pos=view.mapFromScene(finish))

    assert len(calls) == 1 and calls[0]["image_id"] == str(item.image_id)
    assert calls[0]["dx"] == pytest.approx(40.0)
    assert calls[0]["dy"] == pytest.approx(20.0)
    assert item.pos() == before, "the live preview is put back before the operation commits"


def test_a_mixed_selection_drag_keeps_the_generic_command(
    window: GardenPlannerApp, qtbot: Any, png: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The operation addresses ONE image; a mixed drag stays on the generic path (#1170).

    This is the documented limitation: the image moves with the selection through one
    MoveItemsCommand, and move_background_image is not called.
    """
    item = _import(window, png)
    rect = RectangleItem(
        x=item.sceneBoundingRect().center().x() + 150.0,
        y=item.sceneBoundingRect().center().y(),
        width=100.0,
        height=80.0,
        object_type=ObjectType.GENERIC_RECTANGLE,
        layer_id=window.canvas_scene.active_layer.id,
    )
    window.canvas_scene.addItem(rect)
    calls: list[dict[str, Any]] = []
    monkeypatch.setattr(
        plan_setup,
        "move_background_image",
        lambda _ctx, **params: calls.append(params) or {},
    )
    view = window.canvas_view
    view.set_zoom(1.0)
    view.resize(1200, 900)
    view.show()
    qtbot.waitExposed(view)
    view.centerOn(item.sceneBoundingRect().center())
    window.canvas_scene.clearSelection()
    item.setSelected(True)
    rect.setSelected(True)
    image_start, rect_start = QPointF(item.pos()), QPointF(rect.pos())
    depth = view.command_manager.undo_depth
    start = item.mapToScene(item.boundingRect().center())
    finish = start + QPointF(40.0, 20.0)

    qtbot.mousePress(view.viewport(), Qt.MouseButton.LeftButton, pos=view.mapFromScene(start))
    qtbot.mouseMove(view.viewport(), view.mapFromScene(finish))
    qtbot.mouseRelease(
        view.viewport(), Qt.MouseButton.LeftButton, pos=view.mapFromScene(finish)
    )

    image_delta = QPointF(item.pos()) - image_start
    assert calls == [], "a mixed selection keeps the generic drag path"
    assert image_delta == QPointF(rect.pos()) - rect_start, "the selection moved together"
    assert image_delta.x() == pytest.approx(40.0) and image_delta.y() == pytest.approx(20.0)
    assert view.command_manager.undo_depth == depth + 1
    view.command_manager.undo()
    assert item.pos() == image_start and rect.pos() == rect_start


def test_a_mouse_drag_and_the_tool_save_the_same_position(
    window: GardenPlannerApp, qtbot: Any, png: Path
) -> None:
    item = _import(window, png)
    view = window.canvas_view
    view.set_zoom(1.0)
    view.resize(1200, 900)
    view.show()
    qtbot.waitExposed(view)
    view.centerOn(item.sceneBoundingRect().center())
    start = item.mapToScene(item.boundingRect().center())
    finish = start + QPointF(40.0, 20.0)
    before = item.to_dict()
    before_pos = QPointF(item.pos())
    depth = view.command_manager.undo_depth

    qtbot.mousePress(view.viewport(), Qt.MouseButton.LeftButton, pos=view.mapFromScene(start))
    qtbot.mouseMove(view.viewport(), view.mapFromScene(finish))
    qtbot.mouseRelease(
        view.viewport(), Qt.MouseButton.LeftButton, pos=view.mapFromScene(finish)
    )

    delta = QPointF(item.pos()) - before_pos
    dragged = item.to_dict()
    assert view.command_manager.undo_depth == depth + 1, "one gesture is one undo step"
    view.command_manager.undo()
    assert item.to_dict() == before

    moved = _move_over_mcp(window, qtbot, str(item.image_id), delta.x(), delta.y())

    assert not moved.isError, moved.content
    assert item.to_dict() == dragged, "the drag and the MCP tool save the same position"
    assert view.command_manager.undo_depth == depth + 1, "the tool call is exactly one step"
    view.command_manager.undo()
    assert item.to_dict() == before
