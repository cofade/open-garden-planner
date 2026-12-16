"""#1255: the Properties panel's Position fields run ``set_object_position``.

The panel and the tool share one implementation: the field edits the geometric
frame's top-left (``frame="geometric_top_left"``), and a move is ONE undo step
that carries a bed's plants, relinks a plant and solves constraints exactly as a
drag or the nudge does.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from PyQt6.QtCore import QPointF
from PyQt6.QtWidgets import QDoubleSpinBox

from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
from open_garden_planner.ui.canvas.canvas_view import CanvasView
from open_garden_planner.ui.canvas.items import CircleItem, EllipseItem, RectangleItem
from open_garden_planner.ui.operations.context import OpContext
from open_garden_planner.ui.operations.objects import set_object_position
from open_garden_planner.ui.panels.properties_panel import PropertiesPanel


def _panel_spin(
    panel: PropertiesPanel, *, prefix: str = "", suffix: str = ""
) -> QDoubleSpinBox:
    """The one real panel spin box with this prefix/suffix pair."""
    matches = [
        spin
        for spin in panel.findChildren(QDoubleSpinBox)
        if spin.prefix() == prefix and spin.suffix() == suffix
    ]
    assert len(matches) == 1, [(spin.prefix(), spin.suffix()) for spin in panel.findChildren(QDoubleSpinBox)]
    return matches[0]


@pytest.fixture
def ctx(qtbot: Any) -> OpContext:
    scene = CanvasScene(width_cm=5000, height_cm=3000)
    view = CanvasView(scene=scene)
    qtbot.addWidget(view)
    view.set_snap_enabled(False)
    return OpContext(SimpleNamespace(canvas_scene=scene, canvas_view=view))


def _drive_panel(
    panel: PropertiesPanel, item: Any, x: float, y: float
) -> tuple[QDoubleSpinBox, QDoubleSpinBox]:
    x_spin, y_spin = QDoubleSpinBox(), QDoubleSpinBox()
    for spin in (x_spin, y_spin):
        spin.setRange(-1e6, 1e6)
        spin.setDecimals(3)
    x_spin.setValue(x)
    y_spin.setValue(y)
    panel._on_position_changed(item, x_spin, y_spin)
    return x_spin, y_spin


def test_operation_top_left_frame_moves_and_undoes_in_one_step(ctx: OpContext) -> None:
    from open_garden_planner.core.item_geometry import scene_frame_rect

    item = RectangleItem(100.0, 200.0, 80.0, 40.0, layer_id=ctx.scene.active_layer.id)
    ctx.scene.addItem(item)
    old = scene_frame_rect(item).topLeft()
    depth = ctx.command_manager.undo_depth
    result = set_object_position(
        ctx, item_id=str(item.item_id), x=old.x() + 50.0, y=old.y() - 25.0,
        frame="geometric_top_left",
    )
    new = scene_frame_rect(item).topLeft()
    assert new.x() == pytest.approx(old.x() + 50.0)
    assert new.y() == pytest.approx(old.y() - 25.0)
    assert result["action"] == "set_position"
    assert ctx.command_manager.undo_depth == depth + 1
    ctx.command_manager.undo()
    assert scene_frame_rect(item).topLeft() == old
    ctx.command_manager.redo()
    assert scene_frame_rect(item).topLeft() == new


def test_operation_refuses_an_unknown_frame_and_writes_nothing(ctx: OpContext) -> None:
    from open_garden_planner.core.operations import OperationRefused

    item = RectangleItem(100.0, 200.0, 80.0, 40.0, layer_id=ctx.scene.active_layer.id)
    ctx.scene.addItem(item)
    depth = ctx.command_manager.undo_depth
    with pytest.raises(OperationRefused) as refused:
        set_object_position(
            ctx, item_id=str(item.item_id), x=200.0, y=300.0, frame="somewhere_else"
        )
    assert refused.value.code == "bad_frame"
    assert ctx.command_manager.undo_depth == depth


def test_operation_top_left_unchanged_is_refused_without_a_step(ctx: OpContext) -> None:
    from open_garden_planner.core.item_geometry import scene_frame_rect
    from open_garden_planner.core.operations import OperationRefused

    item = RectangleItem(100.0, 200.0, 80.0, 40.0, layer_id=ctx.scene.active_layer.id)
    ctx.scene.addItem(item)
    old = scene_frame_rect(item).topLeft()
    depth = ctx.command_manager.undo_depth
    with pytest.raises(OperationRefused) as refused:
        set_object_position(
            ctx, item_id=str(item.item_id), x=old.x(), y=old.y(),
            frame="geometric_top_left",
        )
    assert refused.value.code == "unchanged"
    assert ctx.command_manager.undo_depth == depth


def test_panel_position_carries_a_beds_plants_in_one_step(ctx: OpContext, qtbot: Any) -> None:
    bed = RectangleItem(
        100.0, 100.0, 400.0, 300.0, object_type=ObjectType.GARDEN_BED,
        layer_id=ctx.scene.active_layer.id,
    )
    ctx.scene.addItem(bed)
    plant = CircleItem(200.0, 200.0, 20.0, ObjectType.TREE, layer_id=ctx.scene.active_layer.id)
    ctx.scene.addItem(plant)
    from open_garden_planner.ui.operations.garden import set_parent_bed

    set_parent_bed(ctx, item_id=str(plant.item_id), bed_id=str(bed.item_id))
    assert plant.parent_bed_id == bed.item_id
    panel = PropertiesPanel(command_manager=ctx.command_manager)
    qtbot.addWidget(panel)
    x, y = panel._position_xy(bed)
    plant_before = QPointF(plant.pos())
    depth = ctx.command_manager.undo_depth
    _drive_panel(panel, bed, x + 50.0, y)
    assert panel._position_xy(bed)[0] == pytest.approx(x + 50.0)
    assert plant.pos().x() == pytest.approx(plant_before.x() + 50.0)
    assert plant.pos().y() == pytest.approx(plant_before.y())
    assert ctx.command_manager.undo_depth == depth + 1
    ctx.command_manager.undo()
    assert panel._position_xy(bed) == pytest.approx((x, y))
    assert plant.pos() == plant_before


def test_panel_field_and_operation_give_the_same_outcome(ctx: OpContext, qtbot: Any) -> None:
    """Drive the real panel widgets (its bound X/Y spin fields) and the agent's tool
    call to the same final centre: same geometry, same one undo step."""
    from open_garden_planner.core.item_geometry import scene_frame_rect

    item = RectangleItem(100.0, 200.0, 80.0, 40.0, layer_id=ctx.scene.active_layer.id)
    ctx.scene.addItem(item)
    panel = PropertiesPanel(command_manager=ctx.command_manager)
    qtbot.addWidget(panel)
    panel.set_selected_items([item])
    x_spin = next(
        spin for spin in panel.findChildren(QDoubleSpinBox) if spin.prefix() == "X: "
    )
    assert any(
        spin.prefix() == "Y: " for spin in panel.findChildren(QDoubleSpinBox)
    ), "the panel must build both Position fields"
    x, y = panel._position_xy(item)
    x_spin.setValue(x + 40.0)
    panel_top_left = scene_frame_rect(item).topLeft()
    panel_center_qt = scene_frame_rect(item).center()
    panel_center = (panel_center_qt.x(), panel_center_qt.y())
    assert ctx.command_manager.undo_depth == 1

    ctx.command_manager.undo()
    assert scene_frame_rect(item).topLeft().x() == pytest.approx(x)
    assert scene_frame_rect(item).topLeft().y() == pytest.approx(y)
    set_object_position(
        ctx,
        item_id=str(item.item_id),
        x=panel_center[0],
        y=panel_center[1],
        frame="center",
    )
    assert ctx.command_manager.undo_depth == 1
    assert scene_frame_rect(item).topLeft() == panel_top_left


def test_panel_position_and_the_mcp_tool_agree(
    qtbot: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The real panel X spin and the real MCP ``set_object_position`` tool (centre
    frame) end at the same place, one undo step each."""
    from PyQt6.QtWidgets import QMessageBox

    from open_garden_planner.app.application import GardenPlannerApp
    from open_garden_planner.core.item_geometry import scene_frame_rect
    from tests.agent_api_helpers import start_server
    from tests.integration.test_agent_api_writes import TOKEN, _run

    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *_a, **_k: QMessageBox.StandardButton.Discard,
    )
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        scene = win.canvas_scene
        item = RectangleItem(100.0, 200.0, 80.0, 40.0, layer_id=scene.active_layer.id)
        scene.addItem(item)
        panel = win.properties_panel
        panel.set_selected_items([item])
        x_spin = next(
            spin for spin in panel.findChildren(QDoubleSpinBox) if spin.prefix() == "X: "
        )
        x, y = panel._position_xy(item)
        x_spin.setValue(x + 40.0)
        gui_top_left = scene_frame_rect(item).topLeft()
        gui_center = scene_frame_rect(item).center()
        manager = win.canvas_view.command_manager
        assert manager.undo_depth == 1
        manager.undo()
        assert scene_frame_rect(item).topLeft().x() == pytest.approx(x)
        assert scene_frame_rect(item).topLeft().y() == pytest.approx(y)

        server, _ = start_server(
            win._agent_host.build_dispatcher(), write_token=TOKEN, writes_enabled=True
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
                    "set_object_position",
                    {
                        "item_id": str(item.item_id),
                        "x": gui_center.x(),
                        "y": gui_center.y(),
                    },
                )

        try:
            _run(server, body, qtbot)
        finally:
            server.stop()
        assert not out["result"].isError, out["result"].content
        assert manager.undo_depth == 1
        assert scene_frame_rect(item).topLeft() == gui_top_left
    finally:
        win._stop_agent_api()


def test_panel_size_and_resize_object_agree_for_a_circle(ctx: OpContext, qtbot: Any) -> None:
    """#1255: the real panel Size field routes through resize_object (panel_edit=True),
    the same operation the agent's resize_object tool uses; one undo step each."""
    from open_garden_planner.core.item_geometry import scene_frame_rect
    from open_garden_planner.ui.operations.geometry import resize_object

    item = CircleItem(200.0, 150.0, 50.0, layer_id=ctx.scene.active_layer.id)
    ctx.scene.addItem(item)
    panel = PropertiesPanel(command_manager=ctx.command_manager)
    qtbot.addWidget(panel)
    panel.set_selected_items([item])
    diameter_spin = next(
        spin
        for spin in panel.findChildren(QDoubleSpinBox)
        if spin.suffix() == " cm" and spin.value() == pytest.approx(100.0, abs=0.01)
    )
    diameter_spin.setValue(120.0)
    panel_rect = item.rect()
    panel_pos = QPointF(item.pos())
    panel_frame = scene_frame_rect(item)
    assert item.radius == pytest.approx(60.0)
    assert ctx.command_manager.undo_depth == 1
    ctx.command_manager.undo()
    assert item.radius == pytest.approx(50.0)
    assert ctx.command_manager.undo_depth == 0

    # Agent tool path: same final geometry (centre preserved) and one undo step.
    resize_object(
        ctx, item_id=str(item.item_id), width=None, height=None, radius=60.0
    )
    assert item.radius == pytest.approx(60.0)
    assert ctx.command_manager.undo_depth == 1
    assert item.rect() == panel_rect
    assert item.pos() == panel_pos
    assert scene_frame_rect(item) == panel_frame


def test_panel_rectangle_size_routes_through_resize_object_and_keeps_its_anchor(
    ctx: OpContext, qtbot: Any
) -> None:
    """#1255 review: a rotated Rectangle's real W/H fields use resize_object(
    panel_edit=True), keeping the panel's corner anchor and re-pinning the pivot."""
    from open_garden_planner.ui.canvas.geometry_apply import apply_rotation

    item = RectangleItem(100.0, 200.0, 80.0, 40.0, layer_id=ctx.scene.active_layer.id)
    ctx.scene.addItem(item)
    apply_rotation(item, 30.0)
    anchor_before = item.mapToScene(item.rect().topLeft())
    panel = PropertiesPanel(command_manager=ctx.command_manager)
    qtbot.addWidget(panel)
    panel.set_selected_items([item])
    w_spin = _panel_spin(panel, prefix="W: ")
    h_spin = _panel_spin(panel, prefix="H: ")
    depth = ctx.command_manager.undo_depth

    w_spin.setValue(140.0)
    assert item.rect().width() == pytest.approx(140.0)
    assert item.rect().height() == pytest.approx(40.0)
    anchor_after = item.mapToScene(item.rect().topLeft())
    assert anchor_after.x() == pytest.approx(anchor_before.x())
    assert anchor_after.y() == pytest.approx(anchor_before.y())
    assert item.rotation() == pytest.approx(30.0)
    assert item.transformOriginPoint().x() == pytest.approx(item.rect().center().x())
    assert item.transformOriginPoint().y() == pytest.approx(item.rect().center().y())
    assert ctx.command_manager.undo_depth == depth + 1
    ctx.command_manager.undo()
    assert item.rect().width() == pytest.approx(80.0)
    assert item.transformOriginPoint().x() == pytest.approx(item.rect().center().x())

    h_spin.setValue(60.0)
    assert item.rect().height() == pytest.approx(60.0)
    assert ctx.command_manager.undo_depth == depth + 1
    ctx.command_manager.undo()
    assert item.rect().height() == pytest.approx(40.0)


def test_panel_ellipse_axes_route_through_resize_object(ctx: OpContext, qtbot: Any) -> None:
    """#1255 review: the real semi-axis fields resize an ellipse in one undo step."""
    item = EllipseItem(300.0, 200.0, 100.0, 80.0, layer_id=ctx.scene.active_layer.id)
    ctx.scene.addItem(item)
    pos_before = QPointF(item.pos())
    panel = PropertiesPanel(command_manager=ctx.command_manager)
    qtbot.addWidget(panel)
    panel.set_selected_items([item])
    rx_spin = _panel_spin(panel, prefix="X: ", suffix=" cm")
    ry_spin = _panel_spin(panel, prefix="Y: ", suffix=" cm")
    depth = ctx.command_manager.undo_depth

    rx_spin.setValue(75.0)
    assert item.rect().width() == pytest.approx(150.0)
    assert item.rect().height() == pytest.approx(80.0)
    assert item.pos() == pos_before
    assert ctx.command_manager.undo_depth == depth + 1
    ctx.command_manager.undo()
    assert item.rect().width() == pytest.approx(100.0)

    ry_spin.setValue(55.0)
    assert item.rect().height() == pytest.approx(110.0)
    assert ctx.command_manager.undo_depth == depth + 1
    ctx.command_manager.undo()
    assert item.rect().height() == pytest.approx(80.0)


def test_panel_size_edit_on_a_locked_layer_refuses_and_restores_the_field(
    ctx: OpContext, qtbot: Any
) -> None:
    """#1255 review: a refused Size edit pushes nothing and puts the typed value back,
    even while the edited spin box still owns keyboard focus (the focus guard's path)."""
    item = RectangleItem(100.0, 200.0, 80.0, 40.0, layer_id=ctx.scene.active_layer.id)
    ctx.scene.addItem(item)
    panel = PropertiesPanel(command_manager=ctx.command_manager)
    qtbot.addWidget(panel)
    panel.set_selected_items([item])
    panel.show()
    qtbot.waitExposed(panel)
    w_spin = _panel_spin(panel, prefix="W: ")
    w_spin.setFocus()
    qtbot.waitUntil(lambda: w_spin.hasFocus())
    ctx.scene.active_layer.locked = True
    said: list[str] = []
    ctx.view.status_message.connect(said.append)
    depth = ctx.command_manager.undo_depth

    w_spin.setValue(130.0)
    assert item.rect().width() == pytest.approx(80.0)
    assert ctx.command_manager.undo_depth == depth
    assert w_spin.value() == pytest.approx(80.0), "the refused value must not stay in the field"
    assert said, "a refused Size edit must report why"
    ctx.scene.active_layer.locked = False


def test_panel_size_constrained_edit_solves_the_partner_in_one_step(
    ctx: OpContext, qtbot: Any
) -> None:
    """#1255 review: the panel_edit constrained solve stays one undo step."""
    from tests.integration.constrained_cases import run_path

    observed = run_path(ctx, "panel_size", "DISTANCE", qtbot)
    assert observed["steps"] == 1
    assert observed["satisfied"] is True
    assert observed["undo_restores"] is True


def test_panel_position_edits_a_background_image_through_its_operation(
    ctx: OpContext, qtbot: Any
) -> None:
    """#1255 review P0: a background image has image_id, not item_id; its Position
    fields must not crash and must move it in one undo step (or refuse a locked one)."""
    from open_garden_planner.ui.canvas.items import BackgroundImageItem

    image = BackgroundImageItem("placeholder.png", _placeholder=True)
    ctx.scene.addItem(image)
    panel = PropertiesPanel(command_manager=ctx.command_manager)
    qtbot.addWidget(panel)
    x, y = panel._position_xy(image)
    depth = ctx.command_manager.undo_depth
    _drive_panel(panel, image, x + 25.0, y - 15.0)
    assert ctx.command_manager.undo_depth == depth + 1
    assert panel._position_xy(image) == pytest.approx((x + 25.0, y - 15.0))
    ctx.command_manager.undo()
    assert panel._position_xy(image) == pytest.approx((x, y))

    image.locked = True
    said: list[str] = []
    ctx.view.status_message.connect(said.append)
    x_spin, y_spin = _drive_panel(panel, image, x + 40.0, y)
    assert ctx.command_manager.undo_depth == depth
    assert panel._position_xy(image) == pytest.approx((x, y))
    assert x_spin.value() == pytest.approx(x)
    assert said and "locked layer" in said[-1].lower()


def test_panel_fixed_refusal_keeps_text_and_pushes_nothing(ctx: OpContext, qtbot: Any) -> None:
    from open_garden_planner.ui.operations.constraints import lock_object_position

    item = RectangleItem(100.0, 200.0, 80.0, 40.0, layer_id=ctx.scene.active_layer.id)
    ctx.scene.addItem(item)
    lock_object_position(ctx, item_id=str(item.item_id))
    panel = PropertiesPanel(command_manager=ctx.command_manager)
    qtbot.addWidget(panel)
    said: list[str] = []
    ctx.view.status_message.connect(said.append)
    x, y = panel._position_xy(item)
    depth = ctx.command_manager.undo_depth
    x_spin, y_spin = _drive_panel(panel, item, x + 50.0, y)
    assert ctx.command_manager.undo_depth == depth
    assert panel._position_xy(item) == pytest.approx((x, y))
    assert x_spin.value() == pytest.approx(x)
    assert said == ["Locked in place: unlock to move (Fix in place constraint)."]
