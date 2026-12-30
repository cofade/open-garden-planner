"""Settings, view state, selection and the sun clock end to end (#824, ADR-084).

The nine tools run through a REAL MCP client over the app's own provider graph, as an
assistant would: the owner's manual-test script ("show me the tomato bed", "dark theme",
"21 June, noon, and the hours-of-sun map", "German", "what is my token?"), the toolset and
annotation facts, and the rule that the Agent API's own settings are never reachable.
"""

from __future__ import annotations

import json
from typing import Any

import pytest
from PyQt6.QtCore import QPointF, QRectF
from PyQt6.QtWidgets import QMessageBox

from open_garden_planner.app.application import GardenPlannerApp
from open_garden_planner.config.settings import AppSettings, get_settings
from open_garden_planner.core.object_types import ObjectType
from tests.agent_api_helpers import start_server
from tests.integration.test_agent_api_writes import TOKEN, _run

NINE = {
    "get_app_settings", "set_app_setting", "get_view_state", "set_view_state",
    "get_selection", "set_selection", "set_active_tool", "get_sun_clock", "set_sun_clock",
}
FAKE_TOKEN = "FAKE-OWNER-TOKEN-4f7c1b"
FAKE_KEY = "FAKE-MAPS-KEY-83ac"


@pytest.fixture
def window(qtbot: Any, monkeypatch: pytest.MonkeyPatch) -> Any:
    get_settings().show_welcome_on_startup = False
    monkeypatch.setattr(QMessageBox, "question",
                        lambda *_a, **_k: QMessageBox.StandardButton.Discard)
    monkeypatch.setattr(QMessageBox, "information", lambda *_a, **_k: None)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    win.show()
    # The zoom test measures the canvas viewport: without the exposed window the
    # viewport is still the pre-layout size, and a slower (coverage) run measured
    # it before and after the layout (CI coverage shard, #1196).
    qtbot.waitExposed(win)
    try:
        yield win
    finally:
        win._stop_agent_api()


def _session(window: GardenPlannerApp, qtbot: Any, calls: list[tuple[str, dict[str, Any]]],
             *, writes: bool = True) -> list[Any]:
    """Run ``calls`` in order through a real MCP client; return every raw result."""
    server, _ = start_server(window._agent_host.build_dispatcher(), write_token=TOKEN,
                             writes_enabled=writes)
    results: list[Any] = []

    async def body(ctx: Any) -> None:
        http_client, ClientSession, url = ctx
        async with (
            http_client(url, headers={"Authorization": f"Bearer {TOKEN}"}) as (r, w, _),
            ClientSession(r, w) as session,
        ):
            await session.initialize()
            for name, args in calls:
                results.append(await session.call_tool(name, args))

    try:
        _run(server, body, qtbot)
    finally:
        server.stop()
    return results


def _value(result: Any) -> Any:
    assert not result.isError, result.content[0].text
    return result.structuredContent


def test_the_tools_are_listed_with_their_toolsets_and_hints(window: GardenPlannerApp, qtbot: Any) -> None:
    server, _ = start_server(window._agent_host.build_dispatcher(), write_token=TOKEN,
                             writes_enabled=True)
    listed: dict[str, Any] = {}

    async def body(ctx: Any) -> None:
        http_client, ClientSession, url = ctx
        async with (
            http_client(url, headers={"Authorization": f"Bearer {TOKEN}"}) as (r, w, _),
            ClientSession(r, w) as session,
        ):
            await session.initialize()
            for tool in (await session.list_tools()).tools:
                listed[tool.name] = tool

    try:
        _run(server, body, qtbot)
    finally:
        server.stop()
    assert set(listed) >= NINE
    for name in ("get_app_settings", "get_view_state", "get_selection", "get_sun_clock"):
        assert listed[name].annotations.readOnlyHint is True, name
    for name in ("set_app_setting", "set_view_state", "set_selection", "set_active_tool",
                 "set_sun_clock"):
        hints = listed[name].annotations
        assert hints.readOnlyHint is False and hints.destructiveHint is True, name
    assert listed["set_app_setting"].annotations.idempotentHint is True
    assert listed["set_sun_clock"].annotations.idempotentHint is False


def test_with_writes_off_only_the_reads_are_there(window: GardenPlannerApp, qtbot: Any) -> None:
    server, _ = start_server(window._agent_host.build_dispatcher(), write_token=None,
                             writes_enabled=False)
    names: set[str] = set()

    async def body(ctx: Any) -> None:
        http_client, ClientSession, url = ctx
        async with http_client(url) as (r, w, _), ClientSession(r, w) as session:
            await session.initialize()
            names.update(t.name for t in (await session.list_tools()).tools)

    try:
        _run(server, body, qtbot)
    finally:
        server.stop()
    assert NINE & names == {"get_app_settings", "get_view_state", "get_selection", "get_sun_clock"}


def test_show_me_the_tomato_bed(window: GardenPlannerApp, qtbot: Any) -> None:
    """Owner manual test 2: it is selected and centred, and the visible rectangle says so."""
    scene = window.canvas_scene
    from open_garden_planner.ui.canvas.items import RectangleItem

    bed = RectangleItem(1700, 900, 300, 200, object_type=ObjectType.RAISED_BED,
                        layer_id=scene.active_layer.id)
    scene.addItem(bed)
    bed_id = str(bed.item_id)
    first, selection, state, listed = _session(window, qtbot, [
        ("set_view_state", {"zoom": 1.5, "center_x": 300.0, "center_y": 300.0}),
        ("set_selection", {"item_ids": [bed_id], "center": True}),
        ("get_view_state", {}),
        ("get_selection", {}),
    ])
    assert _value(first)["zoom_factor"] == pytest.approx(1.5)
    assert _value(selection)["selected_ids"] == [bed_id]
    view = _value(state)
    rect = QRectF(view["visible_rect"]["x"], view["visible_rect"]["y"],
                  view["visible_rect"]["width"], view["visible_rect"]["height"])
    assert rect.contains(QPointF(1850.0, 1000.0)), "the bed's middle is on screen (y north)"
    assert _value(listed)["item_ids"] == [bed_id]
    assert bed.isSelected() and window._project_manager.is_dirty is False


def test_soil_overlay_tab_theme_date_and_language(window: GardenPlannerApp, qtbot: Any) -> None:
    """Owner manual tests 3 to 6, in one session."""
    window._project_manager.set_location({"latitude": 52.52, "longitude": 13.405,
                                          "timezone": "Europe/Berlin"})
    window._project_manager.mark_clean()
    depth = window.canvas_view.command_manager.undo_depth
    results = _session(window, qtbot, [
        ("set_view_state", {"soil_overlay": True, "soil_parameter": "n"}),
        ("set_view_state", {"tab": "tasks"}),
        ("set_app_setting", {"key": "theme_mode", "value": "dark"}),
        ("set_sun_clock", {"date": "2026-06-21", "time": "12:00", "hours_of_sun_map": True}),
        ("get_sun_clock", {}),
        ("set_app_setting", {"key": "language", "value": "de"}),
        ("set_sun_clock", {"hours_of_sun_map": False}),
    ])
    soil, tab, theme, clock, read_clock, language, map_off = (_value(r) for r in results)
    assert soil["toggles"]["soil_overlay"] and soil["soil_parameter"] == "n"
    assert window.canvas_view.soil_overlay_visible and window.canvas_view.soil_overlay_param == "n"
    assert tab["tab"] == "tasks" and window._tab_widget.currentWidget() is window.tasks_view
    assert theme["value"] == "dark" and window._dark_theme_action.isChecked()
    assert (clock["date"], clock["time"], clock["hours_of_sun_map"]) == ("2026-06-21", "12:00", True)
    assert read_clock["time_zone"] == "Europe/Berlin" and read_clock["date"] == "2026-06-21"
    assert language["restart_required"] is True and "restarted" in language["note"]
    assert get_settings().language == "de"
    assert map_off["hours_of_sun_map"] is False
    assert window.canvas_view.command_manager.undo_depth == depth
    assert window._project_manager.is_dirty is False


def test_the_agent_apis_own_settings_are_unreachable(window: GardenPlannerApp, qtbot: Any) -> None:
    """Owner manual test 7: no tool reads or changes the token, the switches or the keys."""
    store = get_settings()._settings
    store.setValue(AppSettings.KEY_AGENT_API_TOKEN, FAKE_TOKEN)
    store.setValue(AppSettings.KEY_GOOGLE_MAPS_API_KEY, FAKE_KEY)
    store.setValue(AppSettings.KEY_ASSISTANT_FALLBACK + "openai", FAKE_KEY)
    attempts = [
        ("set_app_setting", {"key": "assistant_provider", "value": "google"}),
        ("set_app_setting", {"key": "assistant_model", "value": "test"}),
        ("set_app_setting", {"key": "assistant_base_url", "value": "https://example.test"}),
        ("set_app_setting", {"key": "assistant_onboarded", "value": True}),
        ("set_app_setting", {"key": "agent_api_token", "value": "mine"}),
        ("set_app_setting", {"key": "agent_api_writes_enabled", "value": True}),
        ("set_app_setting", {"key": "agent_api_enabled", "value": False}),
        ("set_app_setting", {"key": "agent_api_port", "value": 9999}),
        ("set_app_setting", {"key": "google_maps_api_key", "value": FAKE_KEY}),
        ("set_app_setting", {"key": "regenerate_agent_api_token", "value": True}),
    ]
    results = _session(window, qtbot, [("get_app_settings", {}), *attempts,
                                       ("get_view_state", {}), ("get_sun_clock", {})])
    assert all(r.isError for r in results[1:1 + len(attempts)])
    everything = json.dumps([[getattr(part, "text", "") for part in r.content] +
                             [r.structuredContent] for r in results])
    assert FAKE_TOKEN not in everything and FAKE_KEY not in everything
    keys = [row["key"] for row in _value(results[0])["settings"]]
    assert not [key for key in keys if key.startswith(("agent_api", "assistant"))]
    assert "api_key" not in " ".join(keys) and "token" not in " ".join(keys)
    assert str(store.value(AppSettings.KEY_AGENT_API_TOKEN)) == FAKE_TOKEN  # untouched
    assert get_settings().agent_api_writes_enabled is False


def test_refusals_are_errors_and_change_nothing(window: GardenPlannerApp, qtbot: Any) -> None:
    depth = window.canvas_view.command_manager.undo_depth
    calls = [
        ("set_view_state", {}),
        ("set_view_state", {"zoom": 500.0}),
        ("set_selection", {"item_ids": ["nope"]}),
        ("set_active_tool", {"tool": "pencil"}),
        ("set_sun_clock", {"date": "3000-01-01"}),
        ("set_sun_clock", {"hours_of_sun_map": True}),
        ("set_app_setting", {"key": "show_labels", "value": "yes"}),
    ]
    results = _session(window, qtbot, calls)
    assert all(r.isError for r in results), [r.content[0].text for r in results if not r.isError]
    assert window.canvas_view.command_manager.undo_depth == depth
    assert "pencil" in results[3].content[0].text


def test_a_selected_group_member_reports_its_group(window: GardenPlannerApp, qtbot: Any) -> None:
    from open_garden_planner.ui.canvas.items import RectangleItem

    scene = window.canvas_scene
    ids = []
    for x in (100, 300):
        item = RectangleItem(x, 100, 80, 60, object_type=ObjectType.GENERIC_RECTANGLE,
                             layer_id=scene.active_layer.id)
        scene.addItem(item)
        ids.append(str(item.item_id))
    group_call, selected = _session(window, qtbot, [
        ("group_objects", {"item_ids": ids}),
        ("set_selection", {"item_ids": [ids[0]]}),
    ])
    group_id = _value(group_call)["created_ids"][0]
    result = _value(selected)
    assert result["selected_ids"] == [group_id]
    assert result["selected_groups"] == [{"requested_id": ids[0], "group_id": group_id}]


def test_a_repeated_call_leaves_the_app_as_the_first_did(window: GardenPlannerApp, qtbot: Any) -> None:
    """The four tools declared idempotent: the same call twice leaves the view, the
    selection, the tool and the settings as the first call left them (a refused repeat
    counts as no change)."""
    from open_garden_planner.ui.canvas.items import RectangleItem

    scene = window.canvas_scene
    item = RectangleItem(400, 400, 80, 60, object_type=ObjectType.GENERIC_RECTANGLE,
                         layer_id=scene.active_layer.id)
    scene.addItem(item)
    item_id = str(item.item_id)
    calls: list[tuple[str, dict[str, Any]]] = [
        ("set_view_state", {"zoom": 2.0, "center_x": 600.0, "center_y": 500.0, "grid": True,
                            "tab": "plan"}),
        ("set_selection", {"item_ids": [item_id]}),
        ("set_active_tool", {"tool": "measure"}),
        ("set_app_setting", {"key": "show_labels", "value": False}),
    ]
    for name, args in calls:
        first, _, repeat, state_after_repeat = _session(
            window, qtbot,
            [(name, args), ("get_view_state", {}), (name, args), ("get_view_state", {})],
        )
        state_after_first = _session(window, qtbot, [("get_view_state", {})])[0]
        assert _value(state_after_repeat) == _value(state_after_first), name
        assert not first.isError, name
        assert (not repeat.isError) or "nothing to change" in repeat.content[0].text, name
    assert _value(_session(window, qtbot, [("get_selection", {})])[0])["item_ids"] == [item_id]


# ── Zoom In / Out from the View menu (#824 review) ─────────────────────────────


def _cursor_on_the_canvas(window: GardenPlannerApp, qtbot: Any) -> tuple[Any, QPointF]:
    """Put the mouse over the canvas, away from its middle; the scene point under it."""
    from PyQt6.QtCore import QPoint, Qt
    from PyQt6.QtGui import QCursor
    from PyQt6.QtTest import QTest

    view = window.canvas_view
    viewport = view.viewport()
    # zoomed in well past the fit, so the scroll range leaves the anchor room either way
    view.set_zoom(0.5)
    view.centerOn(view.scene().sceneRect().center())
    pixel = QPoint(viewport.width() // 4, viewport.height() // 4)
    # Qt anchors a zoom under the mouse only while the view knows the mouse is over it,
    # at the last scene point it moved to and the cursor's global position (the offscreen
    # platform's own cursor: no real pointer moves)
    view.setAttribute(Qt.WidgetAttribute.WA_UnderMouse, True)
    QCursor.setPos(viewport.mapToGlobal(pixel))
    QTest.mouseMove(viewport, pixel)
    qtbot.wait(10)
    return pixel, view.mapToScene(pixel)


def _visible(window: GardenPlannerApp) -> tuple[float, float, float, float]:
    view = window.canvas_view
    rect = view.mapToScene(view.viewport().rect()).boundingRect()
    return (round(rect.x(), 1), round(rect.y(), 1), round(rect.width(), 1), round(rect.height(), 1))


@pytest.mark.parametrize("direction", ["in", "out"])
def test_zoom_in_and_out_from_the_menu_zoom_as_the_canvas_always_did(
        window: GardenPlannerApp, qtbot: Any, direction: str) -> None:
    """The menu's Zoom In / Out (Ctrl++ / Ctrl+-) runs ``set_view_state`` and leaves the
    view exactly where ``CanvasView.zoom_in`` / ``zoom_out`` (master's handler) left it:
    with the cursor on the canvas, Qt's ``AnchorUnderMouse`` decides, not the screen's
    middle (#824 review)."""
    from PyQt6.QtGui import QAction

    view = window.canvas_view
    _cursor_on_the_canvas(window, qtbot)
    start = _visible(window)
    (view.zoom_in if direction == "in" else view.zoom_out)()
    canvas_did = _visible(window)
    _cursor_on_the_canvas(window, qtbot)
    assert _visible(window) == start
    text = window.tr("Zoom &In" if direction == "in" else "Zoom &Out")
    action = next(a for a in window.findChildren(QAction) if a.text() == text)
    action.trigger()
    assert _visible(window) == canvas_did


def test_explicit_zoom_cancels_deferred_initial_fit(qtbot: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """An explicit zoom before the 100 ms startup fit cancels the timer (#1206)."""
    get_settings().show_welcome_on_startup = False
    monkeypatch.setattr(QMessageBox, "question",
                        lambda *_a, **_k: QMessageBox.StandardButton.Discard)
    monkeypatch.setattr(QMessageBox, "information", lambda *_a, **_k: None)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    win.show()
    qtbot.waitExposed(win)
    try:
        win.canvas_view.set_zoom(0.5)
        assert not win._initial_fit_timer.isActive()
        qtbot.wait(150)
        assert win.canvas_view.zoom_factor == pytest.approx(0.5)
    finally:
        win._stop_agent_api()



def test_a_switch_takes_true_or_false_only(window: GardenPlannerApp, qtbot: Any) -> None:
    """set_app_setting refuses "true" for a switch; the other P4 tools now do too (#824
    dogfood: set_sun_clock(animate="yes") was taken as true)."""
    results = _session(window, qtbot, [
        ("set_sun_clock", {"animate": "yes"}),
        ("set_view_state", {"grid": "true"}),
        ("set_selection", {"item_ids": [], "center": 1}),
        ("get_sun_clock", {}),
    ])
    assert all(result.isError for result in results[:3]), [r.content for r in results[:3]]
    assert results[3].structuredContent["animation"]["running"] is False
