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
from PyQt6.QtCore import QCoreApplication, QPointF, Qt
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


def _mixed_setup(
    window: GardenPlannerApp, qtbot: Any, png: Path
) -> tuple[Any, RectangleItem, Any, QPointF]:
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
    view = window.canvas_view
    view.set_zoom(1.0)
    view.resize(1200, 900)
    view.show()
    qtbot.waitExposed(view)
    view.centerOn(item.sceneBoundingRect().center())
    window.canvas_scene.clearSelection()
    item.setSelected(True)
    rect.setSelected(True)
    return item, rect, view, item.mapToScene(item.boundingRect().center())


def _drag(qtbot: Any, view: Any, start: QPointF, finish: QPointF) -> None:
    qtbot.mousePress(view.viewport(), Qt.MouseButton.LeftButton, pos=view.mapFromScene(start))
    qtbot.mouseMove(view.viewport(), view.mapFromScene(finish))
    qtbot.mouseRelease(
        view.viewport(), Qt.MouseButton.LeftButton, pos=view.mapFromScene(finish)
    )


def test_a_mixed_selection_drag_commits_the_image_through_the_operation(
    window: GardenPlannerApp, qtbot: Any, png: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A selected image + a shape: the image's move is the operation's command (#1188).

    One undo step restores both; the image's saved position equals what
    ``move_background_image`` saves for the same displacement.
    """
    item, rect, view, start = _mixed_setup(window, qtbot, png)
    builds: list[dict[str, Any]] = []
    real = plan_setup.background_image_move_command

    def spy(ctx: Any, **params: Any) -> Any:
        builds.append(params)
        return real(ctx, **params)

    monkeypatch.setattr(plan_setup, "background_image_move_command", spy)
    before = item.to_dict()
    image_start, rect_start = QPointF(item.pos()), QPointF(rect.pos())
    depth = view.command_manager.undo_depth

    _drag(qtbot, view, start, start + QPointF(40.0, 20.0))

    delta = QPointF(item.pos()) - image_start
    assert len(builds) == 1 and builds[0]["image_id"] == str(item.image_id)
    assert delta.x() == pytest.approx(40.0) and delta.y() == pytest.approx(20.0)
    assert QPointF(rect.pos()) - rect_start == delta, "the selection moved together"
    assert view.command_manager.undo_depth == depth + 1, "one undo step for both"
    dragged = item.to_dict()
    dragged_view = plan_setup._image_view(item)
    view.command_manager.undo()
    assert item.pos() == image_start and rect.pos() == rect_start
    assert item.to_dict() == before
    view.command_manager.redo()
    assert item.to_dict() == dragged and QPointF(rect.pos()) - rect_start == delta
    view.command_manager.undo()

    _move_over_mcp(window, qtbot, str(item.image_id), delta.x(), delta.y())
    assert item.to_dict() == dragged, "the mixed drag and the tool save the same position"
    listed = {
        i["image_id"]: i
        for i in plan_setup.list_background_images(view.operation_context)["images"]
    }[str(item.image_id)]
    assert (listed["x_cm"], listed["y_cm"]) == (dragged_view["x_cm"], dragged_view["y_cm"])


def test_an_image_locked_mid_drag_stays_put_while_the_objects_move(
    window: GardenPlannerApp, qtbot: Any, png: Path
) -> None:
    """The operation's refusal applies to a mixed drag: the image stays, the shape moves."""
    item, rect, view, start = _mixed_setup(window, qtbot, png)
    finish = start + QPointF(40.0, 20.0)
    image_start, rect_start = QPointF(item.pos()), QPointF(rect.pos())
    depth = view.command_manager.undo_depth

    qtbot.mousePress(view.viewport(), Qt.MouseButton.LeftButton, pos=view.mapFromScene(start))
    qtbot.mouseMove(view.viewport(), view.mapFromScene(finish))
    item.locked = True
    qtbot.mouseRelease(
        view.viewport(), Qt.MouseButton.LeftButton, pos=view.mapFromScene(finish)
    )

    assert "locked" in window.statusBar().currentMessage().lower()
    assert item.pos() == image_start, "the refused image is back where the gesture began"
    assert QPointF(rect.pos()) - rect_start == QPointF(40.0, 20.0)
    assert view.command_manager.undo_depth == depth + 1
    view.command_manager.undo()
    assert rect.pos() == rect_start and item.pos() == image_start


def test_two_images_and_a_shape_move_in_one_undo_step(
    window: GardenPlannerApp, qtbot: Any, png: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    item, rect, view, start = _mixed_setup(window, qtbot, png)
    builds: list[dict[str, Any]] = []
    real = plan_setup.background_image_move_command
    monkeypatch.setattr(
        plan_setup,
        "background_image_move_command",
        lambda ctx, **p: builds.append(p) or real(ctx, **p),
    )
    second = _import(window, png)
    second.setSelected(True)
    starts = [QPointF(i.pos()) for i in (item, second, rect)]
    depth = view.command_manager.undo_depth

    _drag(qtbot, view, start, start + QPointF(40.0, 20.0))

    assert {c["image_id"] for c in builds} == {str(item.image_id), str(second.image_id)}
    for moved, origin in zip((item, second, rect), starts, strict=True):
        assert QPointF(moved.pos()) - origin == QPointF(40.0, 20.0)
    assert view.command_manager.undo_depth == depth + 1
    view.command_manager.undo()
    for restored, origin in zip((item, second, rect), starts, strict=True):
        assert restored.pos() == origin


def test_a_duplicated_image_has_its_own_id_and_moves_alone(
    window: GardenPlannerApp, qtbot: Any, png: Path
) -> None:
    """Edit > Duplicate mints a new image id, so a mixed drag moves the selected copy (#1188)."""
    from open_garden_planner.ui.operations.editing import duplicate_items

    item, rect, view, _start = _mixed_setup(window, qtbot, png)
    outcome = duplicate_items(view.operation_context, [item], 0.0, 0.0)
    copy = next(i for i in outcome.items if isinstance(i, BackgroundImageItem))
    assert copy.image_id != item.image_id
    window.canvas_scene.clearSelection()
    copy.setSelected(True)
    rect.setSelected(True)
    original_start, copy_start = QPointF(item.pos()), QPointF(copy.pos())
    start = copy.mapToScene(copy.boundingRect().center())

    _drag(qtbot, view, start, start + QPointF(40.0, 20.0))

    assert item.pos() == original_start, "the unselected original did not move"
    assert QPointF(copy.pos()) - copy_start == QPointF(40.0, 20.0)


def test_a_plan_with_duplicate_image_ids_loads_with_distinct_ids(
    window: GardenPlannerApp, png: Path
) -> None:
    """A plan saved with two images sharing one id gets a fresh id for the second (#1188)."""
    from open_garden_planner.core.project import ProjectManager

    item = _import(window, png)
    record = item.to_dict()
    first = ProjectManager._deserialize_item(dict(record))
    second = ProjectManager._deserialize_item(dict(record))
    assert first.image_id == second.image_id, "the premise: the record repeats the id"
    from open_garden_planner.core.project import ProjectData

    data = ProjectData(objects=[dict(record), dict(record)])
    items, *_ = window._project_manager._prepare_scene_data(data)
    images = [i for i in items if isinstance(i, BackgroundImageItem)]
    assert len({i.image_id for i in images}) == 2


def test_placeholder_images_preserve_repaired_ids_across_save_and_reopen(
    window: GardenPlannerApp, tmp_path: Path
) -> None:
    """Two placeholders sharing one id save and reopen with their distinct repaired ids."""
    import json

    from open_garden_planner.core.project import ProjectData

    shared_id = "11111111-1111-4111-8111-111111111111"
    record = {
        "type": "background_image",
        "image_id": shared_id,
        "image_path": str(tmp_path / "missing.png"),
        "position": {"x": 10.0, "y": 20.0},
        "opacity": 1.0,
        "locked": False,
        "scale_factor": 1.0,
    }
    initial_path = tmp_path / "duplicate_placeholders.ogp"
    initial_path.write_text(
        json.dumps(ProjectData(objects=[dict(record), dict(record)]).to_dict()),
        encoding="utf-8",
    )

    window._project_manager.load(window.canvas_scene, initial_path)
    loaded = [i for i in window.canvas_scene.items() if isinstance(i, BackgroundImageItem)]
    assert len(loaded) == 2
    assert all(i.is_placeholder for i in loaded)
    repaired_ids = {i.image_id for i in loaded}
    assert len(repaired_ids) == 2

    saved_path = tmp_path / "repaired_placeholders.ogp"
    window._project_manager.save(window.canvas_scene, saved_path)
    saved_payload = json.loads(saved_path.read_text(encoding="utf-8"))
    saved_ids = {
        obj["image_id"]
        for obj in saved_payload["objects"]
        if obj.get("type") == "background_image"
    }
    assert saved_ids == {str(i) for i in repaired_ids}

    window._project_manager.load(window.canvas_scene, saved_path)
    reopened = [i for i in window.canvas_scene.items() if isinstance(i, BackgroundImageItem)]
    assert len(reopened) == 2
    assert all(i.is_placeholder for i in reopened)
    assert {i.image_id for i in reopened} == repaired_ids


def test_duplicated_placeholder_keeps_its_new_id_on_save_and_reopen(
    window: GardenPlannerApp, tmp_path: Path
) -> None:
    """Duplicating a placeholder mints a new id that survives save and reopen."""
    import json

    from open_garden_planner.core.project import ProjectData
    from open_garden_planner.ui.operations.editing import duplicate_items

    record = {
        "type": "background_image",
        "image_id": "22222222-2222-4222-8222-222222222222",
        "image_path": str(tmp_path / "missing.png"),
        "position": {"x": 5.0, "y": 15.0},
        "opacity": 1.0,
        "locked": False,
        "scale_factor": 1.0,
    }
    initial_path = tmp_path / "single_placeholder.ogp"
    initial_path.write_text(
        json.dumps(ProjectData(objects=[record]).to_dict()),
        encoding="utf-8",
    )

    window._project_manager.load(window.canvas_scene, initial_path)
    original = next(i for i in window.canvas_scene.items() if isinstance(i, BackgroundImageItem))
    assert original.is_placeholder

    outcome = duplicate_items(window.canvas_view.operation_context, [original], 10.0, 10.0)
    copy = next(i for i in outcome.items if isinstance(i, BackgroundImageItem))
    assert copy.is_placeholder
    assert copy.image_id != original.image_id
    assert copy.to_dict()["image_id"] == str(copy.image_id)

    expected_ids = {original.image_id, copy.image_id}
    saved_path = tmp_path / "duplicated_placeholder.ogp"
    window._project_manager.save(window.canvas_scene, saved_path)
    window._project_manager.load(window.canvas_scene, saved_path)
    reopened = [i for i in window.canvas_scene.items() if isinstance(i, BackgroundImageItem)]
    assert len(reopened) == 2
    assert {i.image_id for i in reopened} == expected_ids


def test_a_root_and_grouped_image_sharing_an_id_load_with_distinct_ids(
    window: GardenPlannerApp, png: Path
) -> None:
    """Duplicate-id repair walks grouped descendants as well as root items."""
    from open_garden_planner.core.project import ProjectData

    item = _import(window, png)
    record = item.to_dict()
    group_record = {
        "type": "group",
        "name": "Grouped image",
        "children": [dict(record)],
    }
    data = ProjectData(objects=[dict(record), group_record])
    items, *_ = window._project_manager._prepare_scene_data(data)

    images: list[BackgroundImageItem] = []

    def _collect(nodes: list[Any]) -> None:
        for node in nodes:
            if isinstance(node, BackgroundImageItem):
                images.append(node)
            if hasattr(node, "childItems"):
                _collect(node.childItems())

    _collect(items)
    assert len(images) == 2
    assert len({i.image_id for i in images}) == 2


def test_a_pinned_object_still_makes_the_drag_mixed(
    window: GardenPlannerApp, qtbot: Any, png: Path
) -> None:
    """Two images with a FIXED-pinned shape: both commit through the helper, one step,
    and an image locked mid-gesture is refused (#1188)."""
    from open_garden_planner.core.constraints import AnchorRef, AnchorType, ConstraintType

    item, rect, view, start = _mixed_setup(window, qtbot, png)
    second = _import(window, png)
    second.setSelected(True)
    ref = AnchorRef(rect.item_id, AnchorType.CENTER)
    pinned_at = QPointF(rect.pos())
    window.canvas_scene.constraint_graph.add_constraint(
        ref, ref, 0.0, constraint_type=ConstraintType.FIXED,
        target_x=pinned_at.x(), target_y=pinned_at.y(),
    )
    starts = [QPointF(item.pos()), QPointF(second.pos()), QPointF(rect.pos())]
    depth = view.command_manager.undo_depth
    finish = start + QPointF(40.0, 20.0)

    qtbot.mousePress(view.viewport(), Qt.MouseButton.LeftButton, pos=view.mapFromScene(start))
    qtbot.mouseMove(view.viewport(), view.mapFromScene(finish))
    second.locked = True
    qtbot.mouseRelease(
        view.viewport(), Qt.MouseButton.LeftButton, pos=view.mapFromScene(finish)
    )

    assert QPointF(second.pos()) == starts[1], "the image locked mid-drag was refused"
    assert QPointF(item.pos()) - starts[0] == QPointF(40.0, 20.0)
    assert rect.pos() == starts[2]
    assert view.command_manager.undo_depth == depth + 1
    view.command_manager.undo()
    assert item.pos() == starts[0]


def test_two_unlocked_images_and_a_pinned_shape_get_plural_undo_label(
    window: GardenPlannerApp, qtbot: Any, png: Path
) -> None:
    """Two unlocked images with a FIXED-pinned shape combine under the plural undo label."""
    from open_garden_planner.core.constraints import AnchorRef, AnchorType, ConstraintType

    item, rect, view, start = _mixed_setup(window, qtbot, png)
    second = _import(window, png)
    second.setSelected(True)
    ref = AnchorRef(rect.item_id, AnchorType.CENTER)
    pinned_at = QPointF(rect.pos())
    window.canvas_scene.constraint_graph.add_constraint(
        ref, ref, 0.0, constraint_type=ConstraintType.FIXED,
        target_x=pinned_at.x(), target_y=pinned_at.y(),
    )
    starts = [QPointF(item.pos()), QPointF(second.pos()), QPointF(rect.pos())]
    depth = view.command_manager.undo_depth

    _drag(qtbot, view, start, start + QPointF(40.0, 20.0))

    assert QPointF(item.pos()) - starts[0] == QPointF(40.0, 20.0)
    assert QPointF(second.pos()) - starts[1] == QPointF(40.0, 20.0)
    assert rect.pos() == starts[2]
    assert view.command_manager.undo_depth == depth + 1
    assert view.command_manager.undo_description == QCoreApplication.translate(
        "Commands", "Move {count} items"
    ).format(count=2)
    assert view.command_manager.undo_english_description == "Move 2 items"
    view.command_manager.undo()
    assert item.pos() == starts[0]
    assert second.pos() == starts[1]
    assert rect.pos() == starts[2]


def test_an_image_only_drag_bypasses_the_helper_and_undoes_in_one_step(
    window: GardenPlannerApp, qtbot: Any, png: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    item = _import(window, png)
    second = _import(window, png)
    calls: list[Any] = []
    monkeypatch.setattr(
        plan_setup, "background_image_move_command", lambda *_a, **k: calls.append(k)
    )
    view = window.canvas_view
    view.set_zoom(1.0)
    view.resize(1200, 900)
    view.show()
    qtbot.waitExposed(view)
    view.centerOn(item.sceneBoundingRect().center())
    window.canvas_scene.clearSelection()
    item.setSelected(True)
    second.setSelected(True)
    starts = [QPointF(item.pos()), QPointF(second.pos())]
    depth = view.command_manager.undo_depth
    start = item.mapToScene(item.boundingRect().center())

    _drag(qtbot, view, start, start + QPointF(40.0, 20.0))

    assert calls == []
    assert view.command_manager.undo_depth == depth + 1
    view.command_manager.undo()
    assert [QPointF(item.pos()), QPointF(second.pos())] == starts

    # Select both images, lock one before pressing, and drag the unlocked one:
    # only one delta remains, yet the two-image selection still bypasses the lone-image path.
    window.canvas_scene.clearSelection()
    item.setSelected(True)
    second.setSelected(True)
    item.locked = True
    depth = view.command_manager.undo_depth
    second_start = QPointF(second.pos())
    drag_start = second.mapToScene(second.boundingRect().center())

    _drag(qtbot, view, drag_start, drag_start + QPointF(40.0, 20.0))

    assert calls == []
    assert QPointF(second.pos()) - second_start == QPointF(40.0, 20.0)
    assert QPointF(item.pos()) == starts[0]
    assert view.command_manager.undo_depth == depth + 1
    view.command_manager.undo()
    assert QPointF(second.pos()) == second_start
    assert QPointF(item.pos()) == starts[0]


def test_an_image_only_drag_refuses_an_image_locked_mid_gesture(
    window: GardenPlannerApp, qtbot: Any, png: Path
) -> None:
    """Two images selected, one locked before press, the other locked before release:
    neither moves, undo depth is unchanged, and the lock refusal is shown."""
    item = _import(window, png)
    second = _import(window, png)
    view = window.canvas_view
    view.set_zoom(1.0)
    view.resize(1200, 900)
    view.show()
    qtbot.waitExposed(view)
    view.centerOn(item.sceneBoundingRect().center())
    window.canvas_scene.clearSelection()
    item.setSelected(True)
    second.setSelected(True)
    item.locked = True
    starts = [QPointF(item.pos()), QPointF(second.pos())]
    depth = view.command_manager.undo_depth
    drag_start = second.mapToScene(second.boundingRect().center())
    finish = drag_start + QPointF(40.0, 20.0)

    qtbot.mousePress(
        view.viewport(), Qt.MouseButton.LeftButton, pos=view.mapFromScene(drag_start)
    )
    qtbot.mouseMove(view.viewport(), view.mapFromScene(finish))
    second.locked = True
    qtbot.mouseRelease(
        view.viewport(), Qt.MouseButton.LeftButton, pos=view.mapFromScene(finish)
    )

    assert QPointF(item.pos()) == starts[0]
    assert QPointF(second.pos()) == starts[1]
    assert view.command_manager.undo_depth == depth
    assert window.statusBar().currentMessage() == plan_setup.refusal_messages()["locked"]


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
