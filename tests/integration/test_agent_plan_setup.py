"""The plan's own settings end to end (#833): location, canvas size, ruler guides,
background images, seasons and the two permaculture switches.

Each GUI handler (the dialog's answer, the mouse gesture, the context-menu action) runs the
SAME operation the agent's tool runs, and each is ONE undo step. The tools are driven through
a real MCP client over the app's own provider graph, as an agent would call them.

Two defects the issue names are pinned here: changing the canvas size or a guide marked the
plan as changed in neither case, and neither could be undone.
"""

from __future__ import annotations

import base64
import json
from pathlib import Path
from typing import Any

import pytest
from PyQt6.QtCore import QEvent, QPoint, QPointF, Qt
from PyQt6.QtGui import QContextMenuEvent, QMouseEvent
from PyQt6.QtWidgets import QDialog, QInputDialog, QLabel, QMenu, QMessageBox, QPushButton

from open_garden_planner.app.application import GardenPlannerApp
from open_garden_planner.app.settings import get_settings
from open_garden_planner.core.plant_regions import ARIZONA_LOWER_DESERT
from open_garden_planner.core.surroundings import Surroundings
from open_garden_planner.ui.canvas.items import BackgroundImageItem
from open_garden_planner.ui.dialogs.surroundings_dialog import SurroundingsDialog
from tests.agent_api_helpers import start_server
from tests.integration.test_agent_api_writes import TOKEN, _run

_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
)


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


@pytest.fixture
def png(tmp_path: Path) -> Path:
    path = tmp_path / "site.png"
    path.write_bytes(_PNG)
    return path


def _depth(win: GardenPlannerApp) -> int:
    return int(win.canvas_view.command_manager.undo_depth)


def _clean(win: GardenPlannerApp) -> None:
    win._project_manager.mark_clean()
    assert not win._project_manager.is_dirty


def _images(win: GardenPlannerApp) -> list[BackgroundImageItem]:
    return [i for i in win.canvas_scene.items() if isinstance(i, BackgroundImageItem)]


def _undo(win: GardenPlannerApp) -> None:
    win.canvas_view.command_manager.undo()


# --------------------------------------------------------------------------- location


class _FakeLocationDialog:
    answer: dict[str, Any] = {}

    def __init__(self, *_a: Any, **_k: Any) -> None:
        pass

    def exec(self) -> QDialog.DialogCode:
        return QDialog.DialogCode.Accepted

    @property
    def location_data(self) -> dict[str, Any]:
        return dict(self.answer)


def test_set_location_dialog_is_one_undo_step(
    window: GardenPlannerApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    import open_garden_planner.ui.dialogs.location_dialog as module

    monkeypatch.setattr(module, "LocationDialog", _FakeLocationDialog)
    _FakeLocationDialog.answer = {
        "latitude": 52.52,
        "longitude": 13.405,
        "elevation_m": 34.0,
        "frost_dates": {"last_spring_frost": "05-10", "hardiness_zone": "7b"},
        "timezone": "Europe/Berlin",
    }
    _clean(window)
    depth = _depth(window)

    window._on_set_location()

    assert window._project_manager.location == _FakeLocationDialog.answer
    assert _depth(window) == depth + 1
    assert window._project_manager.is_dirty
    assert window.location_label.text().startswith("52.5200")
    assert window._sim_clock.tz is not None and window._sim_clock.tz.key == "Europe/Berlin"
    assert window.canvas_view.command_manager.undo_description == "Set garden location"

    _undo(window)

    assert window._project_manager.location is None
    assert window.location_label.text() == "No location set"
    assert window._sim_clock.tz is None, "the sun and the clock follow the undo too"

    # Confirming the dialog with what is already stored pushes nothing.
    window._on_set_location()
    depth = _depth(window)
    window._on_set_location()
    assert _depth(window) == depth


def test_set_garden_location_region_params_round_trip_and_one_undo(
    window: GardenPlannerApp, qtbot: Any
) -> None:
    """#1250: the region params pass through the MCP tool to the one undo step."""
    pm = window._project_manager
    depth = _depth(window)

    async def calls(session: Any, out: dict[str, Any]) -> None:
        phoenix = {
            "latitude": 33.4484,
            "longitude": -112.074,
            "last_spring_frost": "02-15",
        }
        derived = await session.call_tool("set_garden_location", phoenix)
        out["derived"] = derived.structuredContent
        out["derived_stored"] = dict(pm.location or {})
        out["derived_depth"] = _depth(window)
        user = await session.call_tool(
            "set_garden_location",
            {**phoenix, "region": ARIZONA_LOWER_DESERT, "region_source": "user"},
        )
        out["user"] = user.structuredContent
        out["user_stored"] = dict(pm.location or {})
        out["read"] = (await session.call_tool("get_garden_location", {})).structuredContent
        out["bad_region"] = await session.call_tool(
            "set_garden_location",
            {**phoenix, "region": "moon", "region_source": "user"},
        )
        out["bad_source"] = await session.call_tool(
            "set_garden_location",
            {**phoenix, "region": ARIZONA_LOWER_DESERT, "region_source": "guessed"},
        )
        out["undo_one"] = (await session.call_tool("undo", {})).structuredContent
        out["after_one"] = dict(pm.location or {})
        out["undo_two"] = (await session.call_tool("undo", {})).structuredContent
        out["after_two"] = pm.location

    out = _session(window, qtbot, calls)

    assert out["derived"]["action"] == "set_garden_location"
    assert out["derived_stored"]["region"] == ARIZONA_LOWER_DESERT
    assert out["derived_stored"]["region_source"] == "derived"
    assert out["derived_depth"] == depth + 1
    assert out["user"]["details"]["location"]["region"] == ARIZONA_LOWER_DESERT
    assert out["user"]["details"]["location"]["region_source"] == "user"
    assert out["user_stored"]["region"] == ARIZONA_LOWER_DESERT
    assert out["user_stored"]["region_source"] == "user"
    assert out["read"]["location"]["region"] == ARIZONA_LOWER_DESERT
    assert out["read"]["location"]["region_source"] == "user"
    assert out["bad_region"].isError and "region must be one of" in out["bad_region"].content[0].text
    assert out["bad_source"].isError
    assert "region_source must be" in out["bad_source"].content[0].text
    assert out["undo_one"]["command_description"] == "Set garden location"
    assert out["after_one"] == out["derived_stored"]
    assert out["undo_two"]["command_description"] == "Set garden location"
    assert out["after_two"] is None
    assert _depth(window) == depth


# --------------------------------------------------------------------------- canvas size


class _FakeSizeDialog:
    size = (3000.0, 2500.0)

    def __init__(self, *_a: Any, **_k: Any) -> None:
        pass

    def setWindowTitle(self, _title: str) -> None:
        pass

    def set_dimensions_cm(self, *_a: Any) -> None:
        pass

    def exec(self) -> bool:
        return True

    @property
    def width_cm(self) -> float:
        return self.size[0]

    @property
    def height_cm(self) -> float:
        return self.size[1]


def test_canvas_size_dialog_marks_the_plan_changed_and_is_one_undo_step(
    window: GardenPlannerApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    import open_garden_planner.ui.dialogs as dialogs

    monkeypatch.setattr(dialogs, "NewProjectDialog", _FakeSizeDialog)
    before = (window.canvas_scene.width_cm, window.canvas_scene.height_cm)
    _clean(window)
    depth = _depth(window)

    window._on_canvas_size()

    assert (window.canvas_scene.width_cm, window.canvas_scene.height_cm) == (3000.0, 2500.0)
    assert window._project_manager.is_dirty, "the defect: resizing the canvas never dirtied the plan"
    assert _depth(window) == depth + 1

    _undo(window)

    assert (window.canvas_scene.width_cm, window.canvas_scene.height_cm) == before


def test_canvas_size_dialog_confirmed_unchanged_does_nothing(
    window: GardenPlannerApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    import open_garden_planner.ui.dialogs as dialogs

    monkeypatch.setattr(dialogs, "NewProjectDialog", _FakeSizeDialog)
    _FakeSizeDialog.size = (window.canvas_scene.width_cm, window.canvas_scene.height_cm)
    depth = _depth(window)
    window._on_canvas_size()
    assert _depth(window) == depth


# --------------------------------------------------------------------------- guides


def _mouse(window: GardenPlannerApp, kind: QEvent.Type, x: float, y: float) -> None:
    view = window.canvas_view
    buttons = Qt.MouseButton.NoButton if kind == QEvent.Type.MouseButtonRelease \
        else Qt.MouseButton.LeftButton
    point = QPointF(x, y)
    event = QMouseEvent(kind, point, point, Qt.MouseButton.LeftButton, buttons,
                        Qt.KeyboardModifier.NoModifier)
    handler = {
        QEvent.Type.MouseButtonPress: view.mousePressEvent,
        QEvent.Type.MouseMove: view.mouseMoveEvent,
        QEvent.Type.MouseButtonRelease: view.mouseReleaseEvent,
    }[kind]
    handler(event)


def _drag(window: GardenPlannerApp, start: tuple[float, float], end: tuple[float, float]) -> None:
    _mouse(window, QEvent.Type.MouseButtonPress, *start)
    for step in (0.25, 0.5, 0.75, 1.0):
        _mouse(window, QEvent.Type.MouseMove, start[0] + (end[0] - start[0]) * step,
               start[1] + (end[1] - start[1]) * step)
    _mouse(window, QEvent.Type.MouseButtonRelease, *end)


def _on_screen(window: GardenPlannerApp) -> QPointF:
    """The scene point at the middle of the visible canvas (the window is shown first)."""
    window.resize(1100, 800)
    window.show()
    view = window.canvas_view
    view.viewport().update()
    return view.mapToScene(view.viewport().rect().center())


def _guides(window: GardenPlannerApp) -> list[tuple[bool, float]]:
    return [(g.is_horizontal, g.position) for g in window.canvas_scene.guide_lines]


def test_dragging_a_guide_out_of_the_ruler_is_one_undo_step(window: GardenPlannerApp) -> None:
    _on_screen(window)
    view = window.canvas_view
    _clean(window)
    depth = _depth(window)
    start = (300.0, view.RULER_SIZE / 2)

    _mouse(window, QEvent.Type.MouseButtonPress, *start)
    for y in (60.0, 120.0, 200.0):
        _mouse(window, QEvent.Type.MouseMove, 300.0, y)
        # Mid-gesture the plan's own list is untouched: the gesture paints a draft.
        assert _guides(window) == []
        assert len(view._live_guides()) == 1
        assert _depth(window) == depth
    _mouse(window, QEvent.Type.MouseButtonRelease, 300.0, 200.0)

    assert len(_guides(window)) == 1
    horizontal, position = _guides(window)[0]
    assert horizontal is True
    assert position == pytest.approx(view.mapToScene(300, 200).y())
    assert _depth(window) == depth + 1, "one gesture, one undo step"
    assert window._project_manager.is_dirty, "the defect: a guide edit never dirtied the plan"
    assert view._guide_draft is None

    _undo(window)

    assert _guides(window) == []


def test_moving_and_deleting_a_guide_are_each_one_undo_step(window: GardenPlannerApp) -> None:
    middle = _on_screen(window)
    view = window.canvas_view
    from open_garden_planner.ui.operations.plan_setup import set_guides

    set_guides(window._agent_host.op_context, guides=[
        {"orientation": "horizontal", "position_cm": middle.y()}])
    before = _guides(window)
    row = view.mapFromScene(0, middle.y()).y()
    depth = _depth(window)

    _drag(window, (300.0, float(row)), (300.0, float(row) + 60.0))

    assert _depth(window) == depth + 1
    assert _guides(window)[0][1] != before[0][1]
    _undo(window)
    assert _guides(window) == before

    # Dropping it back on the ruler deletes it, in one step.
    depth = _depth(window)
    _drag(window, (300.0, float(row)), (300.0, view.RULER_SIZE / 2))
    assert _guides(window) == []
    assert _depth(window) == depth + 1
    _undo(window)
    assert _guides(window) == before


def test_a_click_on_a_guide_without_moving_pushes_no_step(window: GardenPlannerApp) -> None:
    middle = _on_screen(window)
    view = window.canvas_view
    from open_garden_planner.ui.operations.plan_setup import set_guides

    set_guides(window._agent_host.op_context, guides=[
        {"orientation": "vertical", "position_cm": middle.x()}])
    column = view.mapFromScene(middle.x(), 0).x()
    depth = _depth(window)

    _mouse(window, QEvent.Type.MouseButtonPress, float(column), 300.0)
    _mouse(window, QEvent.Type.MouseButtonRelease, float(column), 300.0)
    # A press on the ruler that never moves adds no phantom guide either.
    _mouse(window, QEvent.Type.MouseButtonPress, 300.0, view.RULER_SIZE / 2)
    _mouse(window, QEvent.Type.MouseButtonRelease, 300.0, view.RULER_SIZE / 2)

    assert _depth(window) == depth
    assert len(_guides(window)) == 1


def test_the_guide_position_prompt_is_one_undo_step(
    window: GardenPlannerApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    import open_garden_planner.ui.widgets.unit_spin_box as spin
    from open_garden_planner.ui.operations.plan_setup import set_guides

    set_guides(window._agent_host.op_context, guides=[
        {"orientation": "vertical", "position_cm": 500.0},
        {"orientation": "horizontal", "position_cm": 300.0}])
    monkeypatch.setattr(spin, "get_length", lambda *_a, **_k: (123.0, True))
    depth = _depth(window)

    window.canvas_view._edit_guide_position(window.canvas_scene.guide_lines[0])

    assert _guides(window) == [(False, 123.0), (True, 300.0)]
    assert _depth(window) == depth + 1
    _undo(window)
    assert _guides(window) == [(False, 500.0), (True, 300.0)]


def test_a_new_document_starts_without_the_old_plans_guides(window: GardenPlannerApp) -> None:
    from open_garden_planner.ui.operations.plan_setup import set_guides

    set_guides(window._agent_host.op_context, guides=[
        {"orientation": "vertical", "position_cm": 500.0}])
    window._new_project_document(width_cm=2000.0, height_cm=1500.0)
    assert _guides(window) == []


# --------------------------------------------------------------------------- background images


def _import_through_the_menu(
    window: GardenPlannerApp, monkeypatch: pytest.MonkeyPatch, path: Path
) -> None:
    from PyQt6.QtWidgets import QFileDialog

    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *_a, **_k: (str(path), ""))
    window._on_import_background_image()


def test_the_import_menu_is_one_undo_step(
    window: GardenPlannerApp, monkeypatch: pytest.MonkeyPatch, png: Path
) -> None:
    _clean(window)
    depth = _depth(window)

    _import_through_the_menu(window, monkeypatch, png)

    assert len(_images(window)) == 1 and _depth(window) == depth + 1
    assert window._project_manager.is_dirty
    item = _images(window)[0]
    centre = item.sceneBoundingRect().center()
    canvas = window.canvas_scene.canvas_rect.center()
    assert (centre.x(), centre.y()) == pytest.approx((canvas.x(), canvas.y()), abs=2.0)
    _undo(window)
    assert _images(window) == []


def test_importing_a_file_that_is_not_an_image_changes_nothing(
    window: GardenPlannerApp, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    shown: list[str] = []
    monkeypatch.setattr(QMessageBox, "critical", lambda _p, _t, text, *_a: shown.append(text))
    notes = tmp_path / "notes.txt"
    notes.write_text("x")
    depth = _depth(window)

    _import_through_the_menu(window, monkeypatch, notes)

    assert _images(window) == [] and _depth(window) == depth
    assert shown and shown[0].startswith("Failed to import image")


def test_each_image_menu_action_is_one_undo_step(
    window: GardenPlannerApp, monkeypatch: pytest.MonkeyPatch, png: Path
) -> None:
    _import_through_the_menu(window, monkeypatch, png)
    item = _images(window)[0]
    monkeypatch.setattr(QInputDialog, "getInt", lambda *_a, **_k: (50, True))
    manager = window.canvas_view.command_manager

    depth = _depth(window)
    item._show_opacity_dialog()
    assert item.opacity == 0.5 and _depth(window) == depth + 1
    item._toggle_lock()
    assert item.locked and _depth(window) == depth + 2
    item._toggle_lock()
    assert not item.locked and _depth(window) == depth + 3
    item._remove_self()
    assert _images(window) == [] and _depth(window) == depth + 4

    manager.undo()  # the removal
    assert _images(window) == [item]
    manager.undo()  # the unlock
    assert item.locked
    manager.undo()  # the lock
    assert not item.locked
    manager.undo()  # the opacity
    assert item.opacity == 1.0

    # Choosing the opacity it already has pushes no step.
    depth = _depth(window)
    monkeypatch.setattr(QInputDialog, "getInt", lambda *_a, **_k: (100, True))
    item._show_opacity_dialog()
    assert _depth(window) == depth


def test_the_calibration_gesture_is_one_undo_step(
    window: GardenPlannerApp, monkeypatch: pytest.MonkeyPatch, png: Path
) -> None:
    _import_through_the_menu(window, monkeypatch, png)
    item = _images(window)[0]
    scene, view = window.canvas_scene, window.canvas_view
    scene.start_image_calibration(item)
    scene.add_calibration_point(QPointF(100.0, 100.0))
    scene.add_calibration_point(QPointF(200.0, 100.0))
    depth = _depth(window)

    # A zero distance is refused in the field itself; the measurement stays open.
    view._calibration_input.setText("0")
    view._on_calibration_input_entered()
    assert _depth(window) == depth and scene.is_calibrating

    view._calibration_input.setText("400")
    view._on_calibration_input_entered()

    assert _depth(window) == depth + 1 and not scene.is_calibrating
    assert item.scale_factor == pytest.approx(100.0 / 400.0)
    _undo(window)
    assert item.scale_factor == 1.0


def test_recalibrating_a_calibrated_image_gives_the_right_scale(
    window: GardenPlannerApp, monkeypatch: pytest.MonkeyPatch, png: Path
) -> None:
    """The measured distance is on the image as it is drawn now, so a second calibration
    must account for the first (the old code used the scene distance as if it were pixels)."""
    _import_through_the_menu(window, monkeypatch, png)
    item = _images(window)[0]
    scene, view = window.canvas_scene, window.canvas_view
    for first, second, distance in ((QPointF(0, 0), QPointF(60, 0), "20"),
                                    (QPointF(0, 0), QPointF(50, 0), "100")):
        scene.start_image_calibration(item)
        scene.add_calibration_point(first)
        scene.add_calibration_point(second)
        view._calibration_input.setText(distance)
        view._on_calibration_input_entered()
    # After the first: 3 px/cm (the image is 1/3 cm per pixel). The 50 scene units of the
    # second measurement are 150 px; 100 cm for 150 px is 1.5 px/cm.
    assert item.scale_factor == pytest.approx(1.5)


# --------------------------------------------------------------------------- seasons


class _FakeSeasonDialog:
    DialogCode = QDialog.DialogCode
    answer: dict[str, Any] = {}

    def __init__(self, *_a: Any, **_k: Any) -> None:
        pass

    def exec(self) -> QDialog.DialogCode:
        return QDialog.DialogCode.Accepted

    action = "create"

    @property
    def new_season_path(self) -> Path:
        return Path(self.answer["path"])

    @property
    def new_season_year(self) -> int:
        return int(self.answer["year"])

    @property
    def new_season_keep_plants(self) -> bool:
        return False


def test_a_failed_season_write_shows_the_plan_errors_own_text(
    window: GardenPlannerApp, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The Season Manager shows a failed write as the plan error's translated sentence,
    never the raw exception (the field name and category of a PlanValidationError)."""
    import open_garden_planner.ui.dialogs.season_manager_dialog as module
    from open_garden_planner.core.plan_io import PlanValidationError

    monkeypatch.setattr(module, "SeasonManagerDialog", _FakeSeasonDialog)
    plan = tmp_path / "Garden_2025.ogp"
    window._project_manager.set_season(2025)
    window._project_manager.save(window.canvas_scene, plan)

    def failing(*_a: Any, **_k: Any) -> None:
        raise PlanValidationError("width_cm", "canvas")

    monkeypatch.setattr(window._project_manager, "create_new_season", failing)
    shown: list[str] = []
    monkeypatch.setattr(QMessageBox, "critical", lambda _p, _t, text, *_a: shown.append(text))
    _FakeSeasonDialog.answer = {"path": str(tmp_path / "Garden_2026.ogp"), "year": 2026}

    window._on_manage_seasons()

    assert shown and window._plan_error_message(PlanValidationError("width_cm", "canvas")) in shown[0]


def test_the_season_manager_writes_a_linked_season_without_an_undo_step(
    window: GardenPlannerApp, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import open_garden_planner.ui.dialogs.season_manager_dialog as module

    monkeypatch.setattr(module, "SeasonManagerDialog", _FakeSeasonDialog)
    asked: list[str] = []
    monkeypatch.setattr(
        QMessageBox, "question",
        lambda _p, title, *_a, **_k: asked.append(title) or QMessageBox.StandardButton.No,
    )
    plan = tmp_path / "Garden_2025.ogp"
    window._project_manager.set_season(2025)
    window._project_manager.save(window.canvas_scene, plan)
    new_file = tmp_path / "Garden_2026.ogp"
    _FakeSeasonDialog.answer = {"path": str(new_file), "year": 2026}
    depth = _depth(window)

    window._on_manage_seasons()

    assert json.loads(new_file.read_text(encoding="utf-8"))["season_year"] == 2026
    assert {"year": 2026, "file": "Garden_2026.ogp"} in json.loads(
        plan.read_text(encoding="utf-8"))["linked_seasons"]
    assert asked == ["New Season Created"], "the open-it-now question stays in the GUI"
    assert window._project_manager.current_file == plan
    assert _depth(window) == depth

    # The user confirmed overwriting in the save box: the GUI passes overwrite=True.
    window._on_manage_seasons()
    assert new_file.is_file()


# --------------------------------------------------------------------------- permaculture


def test_the_food_forest_button_and_the_switch_are_one_undo_step_each(
    window: GardenPlannerApp,
) -> None:
    layers = len(window.canvas_scene.layers)
    depth = _depth(window)

    panel = window.layers_panel
    panel.food_forest_button.click()  # the real widget, through its declared connection
    assert len(window.canvas_scene.layers) > layers and _depth(window) == depth + 1
    panel.food_forest_button.click()  # nothing new: silent, no step
    assert _depth(window) == depth + 1

    panel.auto_assignment.setChecked(True)
    assert window._project_manager.auto_assign_permaculture_layers is True
    assert _depth(window) == depth + 2
    window.layers_panel.auto_assignment_requested.emit(True)  # already on
    assert _depth(window) == depth + 2

    _undo(window)
    assert window._project_manager.auto_assign_permaculture_layers is False
    _undo(window)
    assert len(window.canvas_scene.layers) == layers


# --------------------------------------------------------------------------- over MCP


def _session(window: GardenPlannerApp, qtbot: Any, calls: Any) -> dict[str, Any]:
    server, _ = start_server(window._agent_host.build_dispatcher(), write_token=TOKEN,
                             writes_enabled=True)
    results: dict[str, Any] = {}

    async def body(ctx: Any) -> None:
        http_client, ClientSession, url = ctx
        async with (
            http_client(url, headers={"Authorization": f"Bearer {TOKEN}"}) as (r, w, _),
            ClientSession(r, w) as session,
        ):
            await session.initialize()
            await calls(session, results)

    try:
        _run(server, body, qtbot)
    finally:
        server.stop()
    return results


@pytest.mark.parametrize("entry", ["properties", "2d", "3d", "cancel"])
def test_editor_routes_are_one_command(
    window: GardenPlannerApp, monkeypatch: pytest.MonkeyPatch, entry: str,
) -> None:
    win = window
    stack = win.canvas_view.command_manager
    depth = stack.undo_depth
    opened = []

    def edit(dialog: SurroundingsDialog) -> QDialog.DialogCode:
        opened.append(dialog.windowTitle())
        assert dialog.surface.currentData() == "meadow"
        dialog.surface.setCurrentIndex(dialog.surface.findData("paved"))
        dialog.height_field.setValue(9)
        return QDialog.DialogCode.Rejected if entry == "cancel" else QDialog.DialogCode.Accepted

    def choose(menu: QMenu, position: QPoint) -> Any:
        action = next(a for a in menu.actions() if a.text() == win._surroundings_action.text())
        if entry == "3d":
            assert menu.parent() is win
            action.trigger()
        return action

    monkeypatch.setattr(SurroundingsDialog, "exec", edit)
    monkeypatch.setattr(QMenu, "exec", choose)
    if entry == "properties":
        next(b for b in win.properties_panel.findChildren(QPushButton)
             if b.text() == win._surroundings_action.text()).click()
    elif entry == "2d":
        win.canvas_view.contextMenuEvent(QContextMenuEvent(
            QContextMenuEvent.Reason.Mouse, QPoint(30, 30), QPoint(80, 80)
        ))
    elif entry == "3d":
        win._workspace.ground_context_requested.emit(QPoint(50, 50))
    else:
        win._surroundings_action.trigger()
    assert len(opened) == 1
    assert stack.undo_depth == depth + int(entry != "cancel")
    if entry != "cancel":
        assert win.canvas_scene.surroundings == Surroundings("paved", 900)
        stack.undo()
    assert win.canvas_scene.surroundings == Surroundings()


@pytest.mark.parametrize("kind", ["meadow", "paved", "gravel"])
def test_empty_properties_follows_surroundings_and_units(
    window: GardenPlannerApp, qtbot: Any, kind: str,
) -> None:
    from open_garden_planner.core.measurement_display import length_text
    from open_garden_planner.core.unit_preference import Quantity, get_unit_preference
    from open_garden_planner.core.units import LengthStyle, UnitSystem

    scene = window.canvas_scene
    panel = window.properties_panel
    dialog = SurroundingsDialog(Surroundings(), window)
    preference = get_unit_preference()
    profile = preference.profile

    def summary_matches(surface: str, height: float) -> bool:
        title = dialog.surface.itemText(dialog.surface.findData(surface))
        value = length_text(height, style=LengthStyle.METRES)
        return any(title in label.text() and value in label.text() for label in panel.findChildren(QLabel))

    try:
        preference.set_quantity_system(Quantity.LENGTH, UnitSystem.METRIC)
        qtbot.waitUntil(lambda: summary_matches("meadow", 0))
        scene.set_surroundings(Surroundings(kind, 900))
        assert summary_matches(kind, 900)
        preference.set_quantity_system(Quantity.LENGTH, UnitSystem.IMPERIAL)
        qtbot.waitUntil(lambda: summary_matches(kind, 900))
        scene.clear()
        assert summary_matches("meadow", 0)
    finally:
        preference.set_profile(profile)


def test_surroundings_precision(window: GardenPlannerApp) -> None:
    value = Surroundings("gravel", 0.00123456789)
    dialog = SurroundingsDialog(value, window)
    dialog.surface.setCurrentIndex(0)
    assert dialog.elevation_cm == value.elevation_cm
    dialog.height_field.setValue(0)
    assert dialog.elevation_cm == 0
    dialog.height_field.setValue(0.29)
    assert dialog.elevation_cm == 29


def test_surroundings_roundtrip_over_mcp(window: GardenPlannerApp, qtbot: Any) -> None:
    pair = {"kind": "gravel", "elevation_cm": 375}
    depth = _depth(window)

    async def calls(session: Any, out: dict[str, Any]) -> None:
        out["write"] = await session.call_tool("set_surroundings", pair)
        out["bad"] = await session.call_tool("set_surroundings", {**pair, "elevation_cm": -1})
        out["read"] = await session.call_tool("get_surroundings", {})
        out["undo"] = await session.call_tool("undo", {})

    out = _session(window, qtbot, calls)
    assert out["write"].structuredContent["details"] == pair
    assert out["bad"].isError
    assert out["read"].structuredContent == pair
    assert out["undo"].structuredContent["command_description"] == "Set surroundings"
    assert window.canvas_scene.surroundings.to_dict() == {"kind": "meadow", "elevation_cm": 0}
    assert _depth(window) == depth


def test_set_garden_location_moves_the_sun_and_one_undo_restores_it(
    window: GardenPlannerApp, qtbot: Any
) -> None:
    """What the app itself reports follows the tool: the sun toolbar knows a place, the
    clock moves to the garden's zone, the status bar names the coordinates; one undo
    takes all of it back."""
    from open_garden_planner.core.solar import plan_place

    pm = window._project_manager
    assert plan_place(pm.location) is None
    assert window._sun_toolbar._location_available is False
    depth = _depth(window)

    async def calls(session: Any, out: dict[str, Any]) -> None:
        berlin = {"latitude": 52.52, "longitude": 13.405, "last_spring_frost": "05-10",
                  "timezone": "Europe/Berlin"}
        out["set"] = (await session.call_tool("set_garden_location", berlin)).structuredContent
        out["read"] = (await session.call_tool("get_garden_location", {})).structuredContent
        out["available"] = window._sun_toolbar._location_available
        out["tz"] = window._sim_clock.tz.key if window._sim_clock.tz else None
        out["label"] = window.location_label.text()
        out["bad"] = await session.call_tool("set_garden_location",
                                             {"latitude": 99.0, "longitude": 0.0})
        out["same"] = await session.call_tool("set_garden_location", berlin)
        out["undone"] = (await session.call_tool("undo", {})).structuredContent
        out["after"] = (window._sun_toolbar._location_available, window._sim_clock.tz,
                        window.location_label.text())

    out = _session(window, qtbot, calls)

    assert out["set"]["action"] == "set_garden_location"
    assert out["set"]["undo_description"] == "Set garden location"
    assert out["read"]["location"]["last_spring_frost"] == "05-10"
    assert out["available"] is True, "the sun toolbar knows the garden has a place"
    assert out["tz"] == "Europe/Berlin", "the app's clock follows the plan's new zone"
    assert out["label"].startswith("52.5200")
    assert out["bad"].isError and "between -90 and 90" in out["bad"].content[0].text
    assert out["same"].isError and "already exactly that" in out["same"].content[0].text
    assert out["undone"]["command_description"] == "Set garden location"
    assert out["after"] == (False, None, "No location set")
    assert plan_place(pm.location) is None
    assert _depth(window) == depth


def test_a_stored_location_without_coordinates_reads_as_none_over_mcp(
    window: GardenPlannerApp, qtbot: Any
) -> None:
    """A hand-edited plan can hold a location the app opens but no tool may choke on."""
    window._project_manager._location = {"frost_dates": {"last_spring_frost": "05-10"}}

    async def calls(session: Any, out: dict[str, Any]) -> None:
        out["read"] = await session.call_tool("get_garden_location", {})
        out["clear"] = await session.call_tool("clear_garden_location", {})

    out = _session(window, qtbot, calls)

    assert not out["read"].isError and out["read"].structuredContent == {"location": None}
    assert not out["clear"].isError, "it is a stored location, so it can still be cleared"
    assert window._project_manager.location is None


def test_the_setup_tools_are_one_undo_step_each_over_mcp(
    window: GardenPlannerApp, qtbot: Any, png: Path, tmp_path: Path
) -> None:
    manager = window.canvas_view.command_manager
    plan = tmp_path / "Garden_2025.ogp"
    window._project_manager.set_season(2025)
    window._project_manager.save(window.canvas_scene, plan)
    window._project_manager.mark_clean()
    depth = manager.undo_depth

    async def calls(session: Any, out: dict[str, Any]) -> None:
        async def call(name: str, args: dict[str, Any]) -> Any:
            return await session.call_tool(name, args)

        out["size"] = await call("set_canvas_size", {"width_cm": 4000, "height_cm": 3000})
        guides = [{"orientation": "vertical", "position_cm": 200.0 * i} for i in range(1, 6)]
        out["guides"] = await call("set_guides", {"guides": guides})
        out["listed_guides"] = (await call("list_guides", {})).structuredContent
        out["off"] = await call("set_guides", {"guides": [
            {"orientation": "vertical", "position_cm": 4001.0}]})
        out["import"] = await call("import_background_image", {"file_path": str(png)})
        image_id = out["import"].structuredContent["details"]["image"]["image_id"]
        out["image"] = await call("set_background_image",
                                  {"image_id": image_id, "opacity": 0.5, "locked": True})
        out["listed"] = (await call("list_background_images", {})).structuredContent
        out["calibrate"] = await call("calibrate_background_image", {
            "image_id": image_id, "x1": 0, "y1": 0, "x2": 1, "y2": 0, "real_distance_cm": 50})
        out["remove"] = await call("remove_background_image", {"image_id": image_id})
        out["forest"] = await call("create_food_forest_layers", {})
        out["forest_again"] = await call("create_food_forest_layers", {})
        out["auto"] = await call("set_permaculture_auto_assign", {"enabled": True})
        out["season"] = await call("create_season", {"year": 2026})
        out["seasons"] = (await call("list_seasons", {})).structuredContent

    out = _session(window, qtbot, calls)

    steps = ["size", "guides", "import", "image", "calibrate", "remove", "forest", "auto"]
    for name in steps:
        assert not out[name].isError, (name, out[name].content)
    assert out["off"].isError and "outside the canvas" in out["off"].content[0].text
    assert out["forest_again"].isError
    assert out["season"].structuredContent["undo_description"] is None
    assert manager.undo_depth == depth + len(steps), "each write was exactly one step"
    assert [g["position_cm"] for g in out["listed_guides"]["guides"]] == [
        200.0, 400.0, 600.0, 800.0, 1000.0]
    listed = out["listed"]["images"][0]
    assert (listed["opacity"], listed["locked"]) == (0.5, True)
    assert out["seasons"]["seasons"][0]["year"] == 2026
    assert (tmp_path / "Garden_2026.ogp").is_file()

    for _ in steps:
        manager.undo()
    assert manager.undo_depth == depth
    assert (window.canvas_scene.width_cm, window.canvas_scene.height_cm) != (4000.0, 3000.0)
    assert _images(window) == [] and _depth(window) == depth
    assert window._project_manager.auto_assign_permaculture_layers is False
    assert window.canvas_scene.guide_lines == []


def test_move_background_image_over_mcp_is_one_undo_step(
    window: GardenPlannerApp, qtbot: Any, png: Path
) -> None:
    """#1170: an agent positions a background image; one undo restores the plan."""
    depth = _depth(window)

    async def calls(session: Any, out: dict[str, Any]) -> None:
        imported = await session.call_tool("import_background_image", {"file_path": str(png)})
        image = imported.structuredContent["details"]["image"]
        out["before"] = image
        out["moved"] = await session.call_tool(
            "move_background_image",
            {"image_id": image["image_id"], "dx": 35.0, "dy": -15.0},
        )
        out["listed"] = (
            await session.call_tool("list_background_images", {})
        ).structuredContent
        out["undo"] = await session.call_tool("undo", {})
        out["after_undo"] = (
            await session.call_tool("list_background_images", {})
        ).structuredContent
        await session.call_tool(
            "set_background_image", {"image_id": image["image_id"], "locked": True}
        )
        out["locked"] = await session.call_tool(
            "move_background_image",
            {"image_id": image["image_id"], "dx": 1.0, "dy": 0.0},
        )

    out = _session(window, qtbot, calls)

    assert not out["moved"].isError, out["moved"].content
    before = out["before"]
    moved = out["moved"].structuredContent["details"]["image"]
    assert (moved["x_cm"], moved["y_cm"]) == (
        before["x_cm"] + 35.0,
        before["y_cm"] - 15.0,
    )
    assert out["listed"]["images"][0] == moved
    assert not out["undo"].isError
    assert out["after_undo"]["images"][0]["x_cm"] == before["x_cm"]
    assert out["after_undo"]["images"][0]["y_cm"] == before["y_cm"]
    assert out["locked"].isError and "locked" in out["locked"].content[0].text
    assert _depth(window) == depth + 2, "import, move; the refusal pushed nothing"


def test_the_write_tools_are_absent_without_the_token_and_the_reads_stay(
    window: GardenPlannerApp, qtbot: Any
) -> None:
    server, _ = start_server(window._agent_host.build_dispatcher(), write_token=None,
                             writes_enabled=False)
    names: dict[str, Any] = {}

    async def body(ctx: Any) -> None:
        http_client, ClientSession, url = ctx
        async with http_client(url) as (r, w, _), ClientSession(r, w) as session:
            await session.initialize()
            names["tools"] = {t.name for t in (await session.list_tools()).tools}

    try:
        _run(server, body, qtbot)
    finally:
        server.stop()
    assert {"get_garden_location", "list_guides", "get_permaculture_auto_assign"} <= names["tools"]
    # A read that names files on this computer needs the token (§8.19).
    assert not names["tools"] & {
        "list_background_images", "list_seasons",
        "set_garden_location", "clear_garden_location", "set_canvas_size", "set_guides",
        "import_background_image", "set_background_image", "move_background_image",
        "calibrate_background_image", "remove_background_image", "create_season",
        "create_food_forest_layers",
        "set_permaculture_auto_assign",
    }


def test_agent_reads_back_permaculture_auto_assign_over_mcp(
    window: GardenPlannerApp, qtbot: Any
) -> None:
    """#1141: set_permaculture_auto_assign can be read back over live MCP."""
    async def calls(session: Any, out: dict[str, Any]) -> None:
        out["before"] = (await session.call_tool("get_permaculture_auto_assign", {})).structuredContent
        out["set"] = await session.call_tool("set_permaculture_auto_assign", {"enabled": True})
        out["after"] = (await session.call_tool("get_permaculture_auto_assign", {})).structuredContent
        out["undo"] = await session.call_tool("undo", {})
        out["reverted"] = (await session.call_tool("get_permaculture_auto_assign", {})).structuredContent

    out = _session(window, qtbot, calls)
    assert out["before"] == {"enabled": False}
    assert not out["set"].isError
    assert out["after"] == {"enabled": True}
    assert not out["undo"].isError
    assert out["reverted"] == {"enabled": False}

