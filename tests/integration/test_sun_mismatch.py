"""US-F3: explicit worker -> badge/panel/wire, invalidation and canopy workflow."""

from datetime import date, time, timedelta
from pathlib import Path
from threading import Event, get_ident

import pytest
from PyQt6.QtCore import QDate, QLocale, QPointF, Qt, QTimer
from PyQt6.QtWidgets import QApplication

from open_garden_planner.app.application import GardenPlannerApp
from open_garden_planner.core.i18n import load_translator
from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.core.project import ProjectManager
from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
from open_garden_planner.ui.canvas.items.circle_item import CircleItem
from open_garden_planner.ui.canvas.items.polygon_item import PolygonItem
from open_garden_planner.ui.object_property_apply import trait_command
from open_garden_planner.ui.theme import ThemeMode, apply_theme, is_dark_theme

DAY = date(2026, 6, 21)
REFERENCE = Path(__file__).parents[1] / "fixtures" / "sun_reference_berlin.ogp"


def reference_scene():
    scene = CanvasScene(2400, 2400)
    for name, y, radius, height, kind, layer in [
        # a spruce: its crown reaches nearly to the ground, so the tomato a metre
        # north of its trunk gets about 4 h, too little for full sun (PR #1050: a tree
        # casts from its crown, and under a crown on a bare trunk a low sun reaches
        # every plant)
        ("Reference tree", 1200, 400, 1000, ObjectType.TREE, "canopy"),
        ("Northern tomato", 1300, 30, 180, ObjectType.PERENNIAL, "herbaceous"),
        ("Southern tomato", 400, 30, 180, ObjectType.PERENNIAL, "herbaceous"),
    ]:
        species = {"common_name": "Tomato" if kind != ObjectType.TREE else "Spruce",
                   "scientific_name": "Solanum lycopersicum" if kind != ObjectType.TREE else "Picea abies",
                   "max_spread_cm": radius * 2, "max_height_cm": height,
                   "sun_requirement": "full_sun", "permaculture_layer": layer}
        item = CircleItem(1200, y, radius, kind, name=name,
                          metadata={"plant_species": species, "object_height_cm": height})
        item.plant_species = species["common_name"]
        scene.addItem(item)
    return scene


@pytest.fixture
def sun_app(qtbot, monkeypatch):
    previous_theme = ThemeMode.DARK if is_dark_theme() else ThemeMode.LIGHT
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    monkeypatch.setattr(win, "_confirm_discard_changes", lambda: True)
    win._load_project_file(str(REFERENCE))
    win._sim_clock.set_date(DAY)
    # The within-day +1-hour assertion must not inherit a late-night host clock.
    win._sim_clock.set_time_of_day(time(12))
    yield win
    win._sun_heatmap.shutdown()
    apply_theme(QApplication.instance(), previous_theme)


def compute(win, qtbot):
    win._sun_toolbar._heatmap_button.setChecked(True)
    readiness = win._live_sun_map.ensure_current()
    qtbot.waitUntil(readiness.done, timeout=30000)
    readiness.result()
    qtbot.waitUntil(lambda: bool(win.sun_exposure_coordinator.evaluations)
                   and any(e.hours is not None for e in win.sun_exposure_coordinator.evaluations.values()))


def by_name(win):
    return {item.name: item for item in win.canvas_scene.items() if hasattr(item, "item_id")}


def sun_records(win, kind="sun_mismatch"):
    return [record for record in win.diagnostics_panel.records if record.kind == kind]


def test_explicit_compute_badges_canopy_invalidation_and_requirements(sun_app, qtbot, monkeypatch):
    win = sun_app
    items = by_name(win)
    north, south, tree = items["Northern tomato"], items["Southern tomato"], items["Reference tree"]
    original = (north.rect(), north.pos(), north.transformOriginPoint(), north.boundingRect())
    qtbot.waitUntil(lambda: len(sun_records(win, "sun_evaluation")) == 3)
    assert win._sun_heatmap.run_count == 0
    win._sun_toolbar._date_edit.setDate(QDate(DAY.year, DAY.month, DAY.day))
    assert win._sim_clock.plan_date == DAY
    compute(win, qtbot)
    north_hours = win.sun_exposure_coordinator.evaluations[str(north.item_id)].hours
    assert north_hours is not None and 0.0 < north_hours < 6.0, north_hours  # partial, not full sun
    assert win.sun_exposure_coordinator.evaluations[str(south.item_id)].hours == 16.5
    assert north._sun_badge.isVisible() and not getattr(south, "_sun_badge", None)
    assert str(north.item_id) in {r.details["receiver_id"] for r in sun_records(win)}
    assert str(south.item_id) not in {r.details["receiver_id"] for r in sun_records(win)}
    assert original == (north.rect(), north.pos(), north.transformOriginPoint(), north.boundingRect())
    tree.setSelected(True)
    qtbot.waitUntil(lambda: win.canopy_panel.tree.topLevelItemCount() == 1)
    row = win.canopy_panel.tree.topLevelItem(0).child(0)
    assert row.text(0) == "Northern tomato" and QLocale().toString(north_hours, "f", 1) in row.text(1) and DAY.isoformat() in row.text(1)
    win.canopy_panel.select_ids(row.data(0, Qt.ItemDataRole.UserRole))
    qtbot.waitUntil(lambda: north.isSelected())
    run_count = win._sun_heatmap.run_count
    win._sim_clock.set_datetime(win._sim_clock.wall + timedelta(hours=1))
    qtbot.wait(120)
    assert win._sun_heatmap.exposure_reason == "ready"
    # A species-snapshot field (no tool edits one: ADR-084, #822), as one undo step.
    command = trait_command(north, "sun_requirement", "full_shade", checked=False)
    assert command is not None
    win.canvas_view.command_manager.execute(command)
    qtbot.waitUntil(lambda: not north._sun_badge.isVisible() and win._sun_heatmap.exposure_reason == "ready")
    assert win._sun_heatmap.exposure_reason == "ready" and win._sun_heatmap.run_count == run_count
    win.canvas_view.command_manager.undo()
    qtbot.waitUntil(lambda: north._sun_badge.isVisible())
    from open_garden_planner.ui.canvas.sun_heatmap import HeatmapWorker
    from tests.integration.test_agent_api_lifecycle import _run, _server

    release = Event()
    run = HeatmapWorker.run
    def held(worker):
        while not release.wait(.01) and not worker._cancelled:
            pass
        run(worker)
    monkeypatch.setattr(HeatmapWorker, "run", held)
    server = _server(win)
    try:
        tree.setPos(200, 0)
        assert not win._live_sun_map.is_current()
        assert win._sun_heatmap.heatmap_visible()  # honestly dated preview remains
        # Exercise the coordinator's real debounce while fresh work is held.
        qtbot.waitUntil(lambda: not sun_records(win) and len(sun_records(win, "sun_evaluation")) == 3
                       and not north._sun_badge.isVisible())
        assert all(e.hours is None for e in win.sun_exposure_coordinator.evaluations.values())
        async def stale_wire(ctx):
            http_client, client_session, url = ctx
            async with http_client(url) as (read, write, _), client_session(read, write) as session:
                await session.initialize()
                mismatches = await session.call_tool("get_diagnostics", {"kind": "sun_mismatch"})
                evaluations = await session.call_tool("get_diagnostics", {"kind": "sun_evaluation"})
                assert not mismatches.isError and not mismatches.structuredContent["result"]
                rows = evaluations.structuredContent["result"]
                assert len(rows) == 3 and all(row["details"]["hours"] is None for row in rows)
        _run(server, stale_wire, qtbot)
    finally:
        release.set()
        server.stop()
    compute(win, qtbot)
    assert win._sun_heatmap.run_count > run_count
    win._sim_clock.set_date(DAY + timedelta(days=1))
    assert win._sun_heatmap.heatmap_visible()
    assert not win._sun_heatmap.receiver_minutes
    compute(win, qtbot)
    assert win._sun_heatmap.displayed_snapshot.day == DAY + timedelta(days=1)


@pytest.mark.parametrize("mode", [ThemeMode.LIGHT, ThemeMode.DARK])
def test_badge_group_navigation_geometry_and_reload(sun_app, qtbot, tmp_path, mode):
    win = sun_app
    compute(win, qtbot)
    north = by_name(win)["Northern tomato"]
    apply_theme(QApplication.instance(), mode)
    win.canvas_view.scale(.3, .3)
    north.setRotation(45)
    # Rotating a round receiver about its corner changes its centre: invalid.
    assert not win._live_sun_map.is_current()
    north.setRotation(0)
    compute(win, qtbot)
    win.canvas_scene.clearSelection()
    north.setSelected(True)
    by_name(win)["Southern tomato"].setSelected(True)
    win.canvas_view.group_selected()
    compute(win, qtbot)
    qtbot.waitUntil(lambda: bool(sun_records(win)))
    root = north.parentItem()
    win.sun_exposure_coordinator.refresh()
    record = next(r for r in sun_records(win) if r.details["receiver_id"] == str(north.item_id))
    assert record.item_ids == [str(root.item_id)]
    win.diagnostics_panel.select_ids(record.item_ids)
    qtbot.waitUntil(lambda: root.isSelected())
    saved = tmp_path / "saved.ogp"
    win._project_manager.save(win.canvas_scene, saved)
    assert "sun_mismatch" not in saved.read_text(encoding="utf-8")
    win._load_project_file(str(saved))
    assert not win._sun_heatmap.receiver_minutes and not win._sun_heatmap.heatmap_visible()


def test_cached_diagnostics_over_real_unauthenticated_mcp(sun_app, qtbot):
    from tests.integration.test_agent_api_lifecycle import _run, _server
    win = sun_app
    compute(win, qtbot)
    run_count = win._sun_heatmap.run_count
    server = _server(win)
    async def body(ctx):
        http_client, client_session, url = ctx
        async with http_client(url) as (read, write, _), client_session(read, write) as session:
            await session.initialize()
            result = await session.call_tool("get_diagnostics", {"kind": "sun_mismatch"})
            assert not result.isError
            assert any(0 < d["details"]["hours"] < 6
                       and d["details"]["measurement_method"] == "ground_cell_centre_excluding_self"
                       for d in result.structuredContent["result"])
    try:
        _run(server, body, qtbot)
    finally:
        server.stop()
    assert win._sun_heatmap.run_count == run_count


@pytest.mark.parametrize("has_location", [False, True])
def test_unmeasured_selection_and_preview_do_not_collect_shadow_geometry(
    sun_app, qtbot, monkeypatch, has_location,
):
    """A UI refresh needs a new footprint only to validate an existing result."""
    from unittest.mock import Mock

    from open_garden_planner.ui import sun_exposure_coordinator as coordinator_module

    win = sun_app
    if not has_location:
        win._project_manager.set_location(None)
    assert win._sun_heatmap.snapshot is None
    assert win._sun_heatmap.displayed_snapshot is None
    collect = Mock(wraps=coordinator_module.collect_exposure_snapshot)
    monkeypatch.setattr(coordinator_module, "collect_exposure_snapshot", collect)
    tree = by_name(win)["Reference tree"]
    # Reproduce the covered-worker ordering: initial evaluations already exist
    # before selection schedules its own refresh (#930).
    win.sun_exposure_coordinator.refresh()
    assert win.sun_exposure_coordinator.evaluations
    assert win.canopy_panel.tree.topLevelItemCount() == 0
    tree.setSelected(True)
    qtbot.waitUntil(lambda: win.canopy_panel.tree.topLevelItemCount() == 1)
    tree.setSelected(False)
    win.canvas_scene.update()  # preview/repaint notification, no content change
    qtbot.waitUntil(lambda: win.canopy_panel.tree.topLevelItemCount() == 0)
    assert win._sun_heatmap.run_count == 0
    assert all(e.hours is None for e in win.sun_exposure_coordinator.evaluations.values())
    if not has_location:
        assert all(e.reason == "no_location" for e in win.sun_exposure_coordinator.evaluations.values())
    assert collect.call_count == 0, "unmeasured diagnostics must not offset every caster"


def test_german_names_hints_canopy_and_badge(sun_app, qtbot):
    win = sun_app
    north = by_name(win)["Northern tomato"]
    north.name = ""
    app = QApplication.instance()
    try:
        assert load_translator(app, "de")
        compute(win, qtbot)
        win.sun_exposure_coordinator.refresh()
        assert "Tomate" in north._sun_badge.toolTip() and "Bodenhöhe" in north._sun_badge.toolTip()
        by_name(win)["Reference tree"].setSelected(True)
        qtbot.waitUntil(lambda: win.canopy_panel.tree.topLevelItemCount() == 1)
        assert win.canopy_panel.tree.topLevelItem(0).child(0).text(0) == "Tomate"
        north.setPos(10, 0)
        qtbot.waitUntil(lambda: any("Nicht bewertet" in win.diagnostics_panel.rows.item(i).text()
                                  for i in range(win.diagnostics_panel.rows.count())))
    finally:
        load_translator(app, "en")


def test_guild_and_sun_records_coexist(sun_app, qtbot, tmp_path):
    from open_garden_planner.core.commands import DeleteItemsCommand
    from open_garden_planner.core.guild_commands import prepare_guild
    from open_garden_planner.services.guild_library import GuildLibrary
    from open_garden_planner.services.species_catalog import offline_catalog

    win = sun_app
    command = prepare_guild(win.canvas_scene, GuildLibrary(user_dir=tmp_path).templates["apple-guild"],
                           offline_catalog(), "Orchard", QPointF(1800, 1800))
    win.canvas_view.command_manager.execute(command)
    win.canvas_view.command_manager.execute(DeleteItemsCommand(win.canvas_scene, [command.items[1]]))
    qtbot.waitUntil(lambda: any(r.kind == "guild_role_missing" for r in win.diagnostics_panel.records))
    assert sun_records(win, "sun_evaluation")
    win.sun_exposure_coordinator.refresh()
    win.guild_coordinator.refresh()
    assert any(r.kind == "guild_role_missing" for r in win.diagnostics_panel.records)
    assert sun_records(win, "sun_evaluation")


@pytest.mark.parametrize("edit", ["height", "spread", "visibility", "delete", "add", "location", "bounds"])
def test_geometry_edits_invalidate_without_recompute(sun_app, qtbot, edit):
    win = sun_app
    compute(win, qtbot)
    tree = by_name(win)["Reference tree"]
    runs = win._sun_heatmap.run_count
    if edit == "height":
        tree.metadata["object_height_cm"] = 900
        tree.update()
    elif edit == "spread":
        tree.metadata["plant_instance"] = {"current_spread_cm": 700}
        tree.update()
    elif edit == "visibility":
        tree.setVisible(False)
    elif edit == "delete":
        win.canvas_scene.removeItem(tree)
    elif edit == "add":
        win.canvas_scene.addItem(CircleItem(300, 300, 50, ObjectType.TREE))
    elif edit == "location":
        win._project_manager.set_location({"latitude": 52.4, "longitude": 13.4})
    else:
        win.canvas_scene.resize_canvas(win.canvas_scene.width_cm + 100, win.canvas_scene.height_cm)
    qtbot.waitUntil(lambda: win._sun_heatmap.exposure_reason == "stale", timeout=1000)
    assert win._sun_heatmap.run_count == runs and not win._sun_heatmap.receiver_minutes


def test_explicit_worker_keeps_gui_responsive(sun_app, qtbot, monkeypatch):
    from open_garden_planner.ui.canvas import sun_heatmap

    entered, release = Event(), Event()
    worker_threads, released = [], []
    gui_thread = get_ident()
    original = sun_heatmap.compute_sun_exposure

    def held_compute(*args, **kwargs):
        worker_threads.append(get_ident())
        entered.set()
        released.append(release.wait(5))
        return original(*args, **kwargs)

    monkeypatch.setattr(sun_heatmap, "compute_sun_exposure", held_compute)
    ticks = []
    timer = QTimer(sun_app)

    def heartbeat():
        if entered.is_set() and not release.is_set():
            ticks.append(1)

    timer.timeout.connect(heartbeat)
    timer.start(10)
    try:
        with qtbot.waitSignal(sun_app._sun_heatmap.finished, timeout=30000) as blocker:
            sun_app._sun_toolbar._heatmap_button.setChecked(True)
            qtbot.waitUntil(lambda: entered.is_set() and len(ticks) >= 3, timeout=5000)
            assert len(worker_threads) == 1 and worker_threads[0] != gui_thread
            assert sun_app._sun_heatmap.is_running and sun_app._sun_heatmap.result_pending
            release.set()
        assert blocker.args == [True] and released == [True]
        qtbot.waitUntil(lambda: any(e.hours is not None for e in
                                  sun_app.sun_exposure_coordinator.evaluations.values()))
    finally:
        release.set()  # never leave a QThread blocked when an assertion fails
        timer.stop()


def test_imported_grouped_concave_plant_badge_is_inside_footprint(sun_app, qtbot, tmp_path):
    from PyQt6.QtGui import QPainterPath

    win = sun_app
    north = by_name(win)["Northern tomato"]
    plant = PolygonItem([QPointF(x + 1150, y + 1280) for x, y in
                         [(0, 0), (100, 0), (100, 20), (20, 20), (20, 100), (0, 100)]],
                        ObjectType.PERENNIAL, name="Concave tomato", metadata=north.metadata.copy())
    win.canvas_scene.removeItem(north)
    win.canvas_scene.addItem(plant)
    plant.setSelected(True)
    by_name(win)["Southern tomato"].setSelected(True)
    win.canvas_view.group_selected()
    saved = tmp_path / "concave.ogp"
    win._project_manager.save(win.canvas_scene, saved)
    win._load_project_file(str(saved))
    compute(win, qtbot)
    plant = by_name(win)["Concave tomato"]
    assert plant.parentItem() is not None
    path = QPainterPath()
    path.addPolygon(plant.polygon())
    path.closeSubpath()
    assert plant._sun_badge.isVisible()
    assert path.contains(plant._sun_badge.mapRectToParent(plant._sun_badge.boundingRect()))


@pytest.mark.parametrize("species", ["unavailable", ["legacy"]])
def test_loaded_tree_with_malformed_species_has_unavailable_canopy(sun_app, qtbot, tmp_path, species):
    win = sun_app
    tree = by_name(win)["Reference tree"]
    tree.metadata["plant_species"] = species
    saved = tmp_path / "legacy.ogp"
    win._project_manager.save(win.canvas_scene, saved)
    win._load_project_file(str(saved))
    by_name(win)["Reference tree"].setSelected(True)
    win.sun_exposure_coordinator.refresh()
    assert "Mature canopy size unavailable" in win.canopy_panel.hint.text()


def test_coordinator_collection_then_clock_write_is_safe(sun_app, qtbot):
    import gc
    import weakref

    from PyQt6 import sip

    win = sun_app
    coordinator = win.sun_exposure_coordinator
    reference = weakref.ref(coordinator)
    coordinator.setParent(None)
    del win.sun_exposure_coordinator
    # Python cyclic collection may run destroyed after weak observers prune.
    del coordinator
    gc.collect()
    qtbot.wait(100)
    assert reference() is None or sip.isdeleted(reference())
    win._sim_clock.set_date(DAY + timedelta(days=1))


if __name__ == "__main__":
    app = QApplication([])
    manager = ProjectManager()
    manager.set_location({"latitude": 52.52, "longitude": 13.405, "name": "Berlin"})
    manager.save(reference_scene(), REFERENCE)
