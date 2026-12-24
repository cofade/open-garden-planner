"""The owner's manual tests of #825, through a real MCP client and the app's providers.

1. A shed held 2 m from a fence: "move the fence one metre north" moves both; one undo
   restores both.
2. A locked pond: "move the pond" is refused with the reason and the way out.
3. Two beds held EQUAL: "make the first bed 3 m wide" resizes both; one undo restores both.
5. A table and a bench grouped: "make the bench red" works; "move the bench to another
   layer" is refused.

(Manual test 4, the Properties panel's size fields, is pinned by the GUI matrix.)
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import pytest
from PyQt6.QtWidgets import QMessageBox

from open_garden_planner.app.application import GardenPlannerApp
from open_garden_planner.app.settings import get_settings
from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.models.layer import Layer
from open_garden_planner.ui.canvas.items import CircleItem, RectangleItem
from tests.agent_api_helpers import start_server
from tests.integration.test_agent_api_writes import TOKEN, _run


@pytest.fixture
def window(qtbot: Any, monkeypatch: pytest.MonkeyPatch) -> Any:
    get_settings().show_welcome_on_startup = False
    monkeypatch.setattr(QMessageBox, "question",
                        lambda *_a, **_k: QMessageBox.StandardButton.Discard)
    app = GardenPlannerApp()
    qtbot.addWidget(app)
    app.canvas_view.set_snap_enabled(False)
    try:
        yield app
    finally:
        app._stop_agent_api()


def _rect(app: Any, x: float, y: float, w: float, h: float,
          kind: ObjectType = ObjectType.GENERIC_RECTANGLE) -> Any:
    item = RectangleItem(0, 0, w, h, object_type=kind,
                         layer_id=app.canvas_scene.active_layer.id)
    item.setPos(x, y)
    item.setTransformOriginPoint(item.rect().center())
    app.canvas_scene.addItem(item)
    return item


def test_the_owners_manual_tests_through_mcp(window: Any, qtbot: Any) -> None:
    scene, manager = window.canvas_scene, window.canvas_view.command_manager
    fence = _rect(window, 1000.0, 1000.0, 400.0, 20.0)
    shed = _rect(window, 1000.0, 1200.0, 300.0, 200.0, ObjectType.GARAGE_SHED)
    pond = _rect(window, 2500.0, 500.0, 300.0, 200.0)
    bed_a = _rect(window, 500.0, 2000.0, 200.0, 100.0, ObjectType.GARDEN_BED)
    bed_b = _rect(window, 1000.0, 2000.0, 200.0, 100.0, ObjectType.GARDEN_BED)
    table = _rect(window, 3000.0, 2000.0, 200.0, 100.0)
    bench = CircleItem(3300.0, 2050.0, 30.0, object_type=ObjectType.PERENNIAL,
                       layer_id=scene.active_layer.id)
    scene.addItem(bench)
    other_layer = Layer(name="Furniture")
    scene.add_layer(other_layer)
    ids = {name: str(item.item_id) for name, item in {
        "fence": fence, "shed": shed, "pond": pond, "a": bed_a, "b": bed_b,
        "table": table, "bench": bench}.items()}

    server, _ = start_server(window._agent_host.build_dispatcher(), write_token=TOKEN,
                             writes_enabled=True)

    async def body(ctx: Any) -> None:
        http_client, ClientSession, url = ctx
        async with (
            http_client(url, headers={"Authorization": f"Bearer {TOKEN}"}) as (r, w, _),
            ClientSession(r, w) as session,
        ):
            await session.initialize()

            async def call(name: str, args: dict[str, Any]) -> Any:
                return await session.call_tool(name, args)

            out: dict[str, Any] = {}
            # set-up through the tools an agent would use
            await call("add_constraint", {"constraint_type": "DISTANCE",
                                          "a_item_id": ids["shed"], "b_item_id": ids["fence"],
                                          "value": 200.0})
            await call("lock_object_position", {"item_id": ids["pond"]})
            await call("add_constraint", {"constraint_type": "EQUAL",
                                          "a_item_id": ids["a"], "a_anchor_type": "EDGE_TOP",
                                          "b_item_id": ids["b"], "b_anchor_type": "EDGE_TOP"})
            grouped = await call("group_objects", {"item_ids": [ids["table"], ids["bench"]]})
            out["group"] = grouped.structuredContent
            # 1. the fence one metre north: the shed follows; one undo restores both
            async def centres() -> list[tuple[float, float]]:
                rows = [(await call("get_geometry", {"item_id": ids[k]})).structuredContent
                        for k in ("fence", "shed")]
                return [(row["center_x_cm"], row["center_y_cm"]) for row in rows]

            out["before"] = await centres()
            out["move"] = (await call("move_object", {"item_id": ids["fence"], "dx": 0.0,
                                                      "dy": 100.0})).structuredContent
            out["after_move"] = (await call("list_constraints", {})).structuredContent
            out["undo1"] = (await call("undo", {})).structuredContent
            out["after_undo"] = await centres()
            # 2. the locked pond
            refused = await call("move_object", {"item_id": ids["pond"], "dx": 50.0, "dy": 0.0})
            out["pond"] = (refused.isError, refused.content[0].text)
            # 3. the first bed 3 m wide: both beds change; one undo restores both
            out["resize"] = (await call("resize_object", {"item_id": ids["a"],
                                                          "width": 300.0})).structuredContent
            out["undo3"] = (await call("undo", {})).structuredContent
            # 5. the bench red; the bench to another layer refused
            out["red"] = (await call("set_object_properties", {
                "item_ids": [ids["bench"]], "properties": {"fill_color": "#FF0000"}})).isError
            layer = await call("set_object_layer", {"item_id": ids["bench"],
                                                    "layer_id": str(other_layer.id)})
            out["layer"] = (layer.isError, layer.content[0].text)
            body.out = out  # type: ignore[attr-defined]

    try:
        _run(server, body, qtbot)
    finally:
        server.stop()
    out = body.out  # type: ignore[attr-defined]

    moved = {row["item_id"] for row in out["move"]["moved_objects"]}
    assert moved == {ids["fence"], ids["shed"]}
    assert all(row["satisfied"] for row in out["after_move"]["constraints"])
    assert out["undo1"] is not None
    assert out["after_undo"] == out["before"], "one undo restores the fence and the shed"
    assert out["pond"][0] is True and "unlock_object_position" in out["pond"][1]
    assert {row["item_id"] for row in out["resize"]["moved_objects"]} == {ids["a"], ids["b"]}
    assert bed_a.rect().width() == pytest.approx(200.0)
    assert bed_b.rect().width() == pytest.approx(200.0)
    assert out["red"] is False
    assert bench.fill_color.name().upper() == "#FF0000"
    assert bench.parentItem() is not None
    assert out["layer"][0] is True and "member of a group" in out["layer"][1]
    assert manager.can_undo


def test_drag_back_to_origin_discards_solver_vertex_preview(window: Any) -> None:
    from PyQt6.QtCore import QPointF

    from tests.integration.constrained_cases import all_satisfied, deformable_partner

    view = window.canvas_view
    moving, poly = deformable_partner(view.operation_context)
    depth = len(view.command_manager._undo_stack)
    start = QPointF(poly._get_vertex_position(0))
    view._drag_start_positions = {moving: QPointF(moving.pos())}
    view._drag_vertex_starts = {(id(poly), 0): (poly, 0, start)}
    poly._move_vertex_to(0, start + QPointF(3, 0))
    view._finalize_drag_move()
    assert poly._get_vertex_position(0) == start
    assert all_satisfied(view.operation_context)
    assert not view._drag_vertex_starts
    assert len(view.command_manager._undo_stack) == depth


@pytest.mark.parametrize("gesture", ["panel", "drag"])
def test_constrained_gui_moves_have_english_mcp_history(
    window: Any, qtbot: Any, gesture: str
) -> None:
    from PyQt6.QtCore import QCoreApplication, QPointF

    from tests.integration.constrained_cases import build_case, panel_position

    view = window.canvas_view
    with _german_translation():
        items = build_case(view.operation_context, "DISTANCE")
        moving, partner = items["A"], items["B"]
        if gesture == "panel":
            panel_position(view.operation_context, moving, window.properties_panel)
            english = "Move item"
            german = QCoreApplication.translate("Commands", "Move item")
        else:
            view._drag_start_positions = {moving: QPointF(moving.pos())}
            view._constraint_propagated_starts = {partner: QPointF(partner.pos())}
            for item in (moving, partner):
                item.moveBy(50, 0)
            view._finalize_drag_move()
            english = "Move items (constrained)"
            german = QCoreApplication.translate("Commands", "Move items (constrained)")

        assert english != german
        assert view.command_manager.undo_description == german
        server, _ = start_server(
            window._agent_host.build_dispatcher(), write_token=TOKEN, writes_enabled=True
        )

        async def body(ctx: Any) -> None:
            http_client, ClientSession, url = ctx
            async with (
                http_client(url, headers={"Authorization": f"Bearer {TOKEN}"}) as (r, w, _),
                ClientSession(r, w) as session,
            ):
                await session.initialize()
                history = await session.call_tool("get_history", {})
                assert history.structuredContent["next_undo_text"] == english
                undo = await session.call_tool("undo", {})
                assert undo.structuredContent["command_description"] == english
                redo = await session.call_tool("redo", {})
                assert redo.structuredContent["command_description"] == english

        try:
            _run(server, body, qtbot)
        finally:
            server.stop()
        assert view.command_manager.undo_description == german


@contextmanager
def _german_translation() -> Iterator[None]:
    from pathlib import Path

    from PyQt6.QtCore import QCoreApplication, QTranslator

    qm_path = (
        Path(__file__).resolve().parents[2]
        / "src"
        / "open_garden_planner"
        / "resources"
        / "translations"
        / "open_garden_planner_de.qm"
    )
    translator = QTranslator()
    assert translator.load(str(qm_path))
    app = QCoreApplication.instance()
    assert app is not None
    app.installTranslator(translator)
    try:
        yield
    finally:
        app.removeTranslator(translator)


def test_constrained_move_and_history_stay_english_over_mcp_under_de_locale(
    window: Any, qtbot: Any
) -> None:
    """#1112: constrained compound moves and get_history stay English over MCP under de.qm."""
    from PyQt6.QtCore import QCoreApplication

    with _german_translation():
        manager = window.canvas_view.command_manager
        fence = _rect(window, 1000.0, 1000.0, 400.0, 20.0)
        shed = _rect(window, 1000.0, 1200.0, 300.0, 200.0, ObjectType.GARAGE_SHED)
        ids = {"fence": str(fence.item_id), "shed": str(shed.item_id)}
        server, _ = start_server(
            window._agent_host.build_dispatcher(), write_token=TOKEN, writes_enabled=True
        )

        async def body(ctx: Any) -> None:
            http_client, ClientSession, url = ctx
            async with (
                http_client(url, headers={"Authorization": f"Bearer {TOKEN}"}) as (r, w, _),
                ClientSession(r, w) as session,
            ):
                await session.initialize()
                await session.call_tool(
                    "add_constraint",
                    {
                        "constraint_type": "DISTANCE",
                        "a_item_id": ids["shed"],
                        "b_item_id": ids["fence"],
                        "value": 200.0,
                    },
                )
                move_res = await session.call_tool(
                    "move_object", {"item_id": ids["fence"], "dx": 0.0, "dy": 80.0}
                )
                hist_res = await session.call_tool("get_history", {})
                undo_res = await session.call_tool("undo", {})
                resize_res = await session.call_tool(
                    "set_canvas_size", {"width_cm": 4000, "height_cm": 3000}
                )
                resize_hist = await session.call_tool("get_history", {})
                assert not resize_res.isError and not resize_hist.isError
                body.out = {  # type: ignore[attr-defined]
                    "move": move_res.structuredContent,
                    "history": hist_res.structuredContent,
                    "undo": undo_res.structuredContent,
                    "resize": resize_res.structuredContent,
                    "resize_history": resize_hist.structuredContent,
                }

        try:
            _run(server, body, qtbot)
        finally:
            server.stop()

        out = body.out  # type: ignore[attr-defined]
        assert out["move"]["undo_description"] == "Move item"
        assert out["history"]["next_undo_text"] == "Move item"
        assert out["undo"]["command_description"] == "Move item"
        assert out["resize"]["undo_description"] == "Resize canvas"
        assert out["resize_history"]["next_undo_text"] == "Resize canvas"
        gui_label = QCoreApplication.translate("Commands", "Resize canvas")
        assert gui_label != "Resize canvas"
        assert manager.undo_description == gui_label


def test_mcp_refusals_for_construction_layer_and_object_height(
    window: Any, qtbot: Any
) -> None:
    """#1131 & #1117: construction-helper layer refusal, site-read cleanliness, and set_object_height refusals."""
    from PyQt6.QtCore import QPointF

    from open_garden_planner.ui.canvas.items import BackgroundImageItem, TextItem
    from open_garden_planner.ui.canvas.items.construction_item import (
        ConstructionCircleItem,
        ConstructionLineItem,
    )

    scene = window.canvas_scene
    manager = window.canvas_view.command_manager
    locked_layer = Layer(name="Locked", locked=True)
    extra_layer = Layer(name="Extra")
    scene.add_layer(locked_layer)
    scene.add_layer(extra_layer)

    cline = ConstructionLineItem(QPointF(100.0, 100.0), QPointF(400.0, 100.0))
    ccircle = ConstructionCircleItem(500.0, 500.0, 100.0)
    scene.addItem(cline)
    scene.addItem(ccircle)

    locked_rect = RectangleItem(
        0, 0, 200, 100, object_type=ObjectType.GARAGE_SHED, layer_id=locked_layer.id
    )
    scene.addItem(locked_rect)
    a = _rect(window, 1000.0, 1000.0, 150.0, 100.0)
    b = _rect(window, 1300.0, 1000.0, 150.0, 100.0)
    note = TextItem(200.0, 200.0, "Note", layer_id=scene.active_layer.id)
    scene.addItem(note)
    background = BackgroundImageItem("plan.png", _placeholder=True)
    scene.addItem(background)

    window._project_manager.mark_clean()
    manager.clear()

    server, _ = start_server(
        window._agent_host.build_dispatcher(), write_token=TOKEN, writes_enabled=True
    )

    async def body(ctx: Any) -> None:
        http_client, ClientSession, url = ctx
        async with (
            http_client(url, headers={"Authorization": f"Bearer {TOKEN}"}) as (r, w, _),
            ClientSession(r, w) as session,
        ):
            await session.initialize()
            # Site reads leave dirty=False and undo_depth=0 (#1117).
            extents = await session.call_tool("site_extents", {})
            dirty_after_read = window._project_manager.is_dirty
            depth_after_read = manager.undo_depth

            # Construction helpers refused by set_object_layer (#1131).
            res_cline = await session.call_tool(
                "set_object_layer",
                {"item_id": str(cline.item_id), "layer_id": str(extra_layer.id)},
            )
            res_ccircle = await session.call_tool(
                "set_object_layer",
                {"item_id": str(ccircle.item_id), "layer_id": str(extra_layer.id)},
            )

            # Height refuses locked items, notes, backgrounds and group members (#1117).
            res_locked = await session.call_tool(
                "set_object_height",
                {"item_id": str(locked_rect.item_id), "height_cm": 250.0},
            )
            res_note = await session.call_tool(
                "set_object_height",
                {"item_id": str(note.item_id), "height_cm": 250.0},
            )
            res_image = await session.call_tool(
                "set_object_height",
                {"item_id": str(background.image_id), "height_cm": 250.0},
            )
            dirty_after_refusals = window._project_manager.is_dirty
            depth_after_refusals = manager.undo_depth
            await session.call_tool(
                "group_objects", {"item_ids": [str(a.item_id), str(b.item_id)]}
            )
            res_member = await session.call_tool(
                "set_object_height",
                {"item_id": str(a.item_id), "height_cm": 250.0},
            )
            body.out = {  # type: ignore[attr-defined]
                "extents_err": extents.isError,
                "dirty_after_read": dirty_after_read,
                "depth_after_read": depth_after_read,
                "cline": (res_cline.isError, res_cline.content[0].text),
                "ccircle": (res_ccircle.isError, res_ccircle.content[0].text),
                "locked": (res_locked.isError, res_locked.content[0].text),
                "note": (res_note.isError, res_note.content[0].text),
                "image": (res_image.isError, res_image.content[0].text),
                "dirty_after_refusals": dirty_after_refusals,
                "depth_after_refusals": depth_after_refusals,
                "member": (res_member.isError, res_member.content[0].text),
            }

    try:
        _run(server, body, qtbot)
    finally:
        server.stop()

    out = body.out  # type: ignore[attr-defined]
    assert out["extents_err"] is False
    assert out["dirty_after_read"] is False
    assert out["depth_after_read"] == 0
    assert out["cline"][0] is True and "construction_line" in out["cline"][1]
    assert out["ccircle"][0] is True and "construction_circle" in out["ccircle"][1]
    assert out["locked"][0] is True and "locked" in out["locked"][1].lower()
    assert out["note"][0] is True and "no vertical height" in out["note"][1].lower()
    assert out["image"][0] is True and "No object with id" in out["image"][1]
    assert out["dirty_after_refusals"] is False
    assert out["depth_after_refusals"] == 0
    assert out["member"][0] is True and "group" in out["member"][1].lower()
