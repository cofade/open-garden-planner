"""US-F4: real scrubber → shared clock → visibility, history and outputs."""

import json
import subprocess
import sys
from datetime import date

import pytest
from PyQt6.QtCore import QDate, QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QMouseEvent

from open_garden_planner.agent_api.mapping import plan_summary_from_snapshot
from open_garden_planner.agent_api.queries import list_objects
from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.core.plan_timeline import month_number
from open_garden_planner.ui.canvas.items.circle_item import CircleItem
from open_garden_planner.ui.canvas.items.rectangle_item import RectangleItem
from open_garden_planner.ui.plant_lifetime import change_lifetime_date
from tests.operation_calls import call_op


@pytest.fixture
def win(qtbot, monkeypatch):
    from open_garden_planner.app.application import GardenPlannerApp

    app = GardenPlannerApp()
    monkeypatch.setattr(app, "_confirm_discard_changes", lambda: True)
    qtbot.addWidget(app)
    app._sim_clock.set_date(date(2026, 6, 1))
    return app


def plant(win, name, planted=None, removed=None, x=400):
    item = CircleItem(x, 400, 50, object_type=ObjectType.TREE, name=name)
    item.metadata["plant_species"] = {
        "scientific_name": name, "common_name": name,
        "max_height_cm": 800, "max_spread_cm": 600,
    }
    item.metadata["plant_instance"] = {k: v for k, v in (
        ("planting_date", planted), ("removal_date", removed)) if v}
    item.metadata["plant_instance"]["current_height_cm"] = 150
    win.canvas_scene.addItem(item)
    return item


def scrub(win, year, month):
    win._sun_toolbar._month_slider.setValue(month_number(date(year, month, 1)))


def test_month_scrub_shared_date_growth_and_half_open_visibility(win):
    from open_garden_planner.ui.view3d.snapshot import snapshot_records

    apple = plant(win, "Apple", "2024-04-01")
    lettuce = plant(win, "Lettuce", "2026-05-01", x=700)
    hazel = plant(win, "Hazel", removed="2027-03-01", x=1000)
    bed = RectangleItem(100, 100, 200, 200, object_type=ObjectType.GARDEN_BED)
    win.canvas_scene.addItem(bed)
    win.canvas_scene.refresh_timeline()
    scrub(win, 2025, 6)
    assert win._sim_clock.plan_date == date(2025, 6, 1)
    assert win._sun_toolbar._date_edit.date() == QDate(2025, 6, 1)
    assert apple.isVisible() and hazel.isVisible() and not lettuce.isVisible()
    assert bed.isVisible()
    young = snapshot_records(win.canvas_scene, win._sim_clock.plan_date)
    assert len(young) == 3
    scrub(win, 2027, 3)
    assert not hazel.isVisible() and lettuce.isVisible()
    scrub(win, 2030, 6)
    grown = snapshot_records(win.canvas_scene, win._sim_clock.plan_date)
    # Exact US-E8 growth values are covered by its own tests; this pins routing.
    from open_garden_planner.core.object_height import effective_height_cm

    assert effective_height_cm(apple.object_type, apple.metadata, date(2030, 6, 1)) > effective_height_cm(
        apple.object_type, apple.metadata, date(2025, 6, 1))
    assert len(grown) == 3
    assert win._sun_toolbar._today_button.text() == "Future"


def test_canvas_sprite_regrows_through_real_render_without_resizing_footprint(win):
    from PyQt6.QtGui import QImage, QPainter

    from open_garden_planner.services.scene_rendering import render_scene_region

    item = plant(win, "Apple", "2024-04-01")
    item.set_global_labels_visible(False)
    win.canvas_scene.set_shadows_enabled(False)
    win._spacing_circles_enabled = False
    win.canvas_scene.set_spacing_circles_visible(False)
    footprint = item.rect()

    def painted_pixels():
        image = QImage(400, 400, QImage.Format.Format_RGB32)
        image.fill(Qt.GlobalColor.white)
        painter = QPainter(image)
        render_scene_region(win.canvas_scene, painter, QRectF(0, 0, 400, 400), QRectF(0, 0, 800, 800))
        painter.end()
        background = win.canvas_scene.CANVAS_COLOR.rgb()
        return sum(image.pixel(x, y) != background for x in range(100, 300) for y in range(100, 300))

    scrub(win, 2025, 6)
    young = painted_pixels()
    scrub(win, 2030, 6)
    assert painted_pixels() > young
    assert item.rect() == footprint


def test_panel_removal_edit_clear_undo_redo_and_roundtrip(win, qtbot, tmp_path):
    item = plant(win, "Apple", "2024-04-01")
    item.setSelected(True)
    panel = win.plant_database_panel
    panel.set_selected_items([item])
    manager = win.canvas_view.command_manager
    before = len(manager._undo_stack)
    panel.removal_date_edit.setDate(QDate(2027, 3, 1))
    assert len(manager._undo_stack) == before + 1
    assert item.metadata["plant_instance"]["removal_date"] == "2027-03-01"
    scrub(win, 2027, 6)
    assert not item.isVisible() and not item.isSelected()
    manager.undo()
    assert item.isVisible()
    manager.redo()
    assert not item.isVisible()
    path = tmp_path / "timeline.ogp"
    win._project_manager.save(win.canvas_scene, path)
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert "as_of_date" not in saved and "agent_meta" not in saved
    assert saved["objects"][0]["metadata"]["plant_instance"]["removal_date"] == "2027-03-01"
    win._load_project_file(str(path))
    loaded = next(i for i in win.canvas_scene.items() if getattr(i, "name", None) == "Apple")
    assert not loaded.isVisible()
    scrub(win, 2026, 6)
    loaded.setSelected(True)
    panel.set_selected_items([loaded])
    panel.clear_removal_button.click()
    assert "removal_date" not in loaded.metadata["plant_instance"]
    assert panel.removal_date_edit.text() == panel.tr("Not removed")
    manager.undo()
    assert loaded.metadata["plant_instance"]["removal_date"] == "2027-03-01"
    qtbot.wait(20)
    assert panel.removal_date_edit.date() == QDate(2027, 3, 1)


def test_planting_date_age_tracks_undo_redo_and_rejected_edits(win, qtbot, monkeypatch):
    from PyQt6.QtWidgets import QMessageBox

    item = plant(win, "Apple", "2024-04-01", "2027-03-01")
    item.setSelected(True)
    panel = win.plant_database_panel
    panel.set_selected_items([item])
    original_age = panel.age_label.text()
    panel.planting_date_edit.setDate(QDate(2025, 4, 1))
    new_age = panel.age_label.text()
    assert new_age != original_age
    manager = win.canvas_view.command_manager
    manager.undo()
    qtbot.wait(20)
    assert panel.planting_date_edit.date() == QDate(2024, 4, 1)
    assert panel.age_label.text() == original_age
    manager.redo()
    qtbot.wait(20)
    assert panel.planting_date_edit.date() == QDate(2025, 4, 1)
    assert panel.age_label.text() == new_age
    warnings = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: warnings.append(args))
    before = len(manager._undo_stack)
    panel.planting_date_edit.setDate(QDate(2027, 3, 1))
    assert warnings and len(manager._undo_stack) == before
    assert panel.planting_date_edit.date() == QDate(2025, 4, 1)
    assert panel.age_label.text() == new_age


def test_hidden_discovery_reveals_date_without_changing_time(win):
    item = plant(win, "Hazel", "2024-04-01", "2027-03-01")
    scrub(win, 2028, 6)
    toolbar = win._sun_toolbar
    toolbar._populate_hidden()
    action = toolbar._hidden_menu.actions()[0]
    assert "Hazel" in action.text() and "2027-03-01" in action.text()
    old_time = win._sim_clock.time_of_day
    action.trigger()
    assert item.isVisible() and item.isSelected()
    assert win._sim_clock.plan_date == date(2027, 2, 28)
    assert win._sim_clock.time_of_day == old_time


def test_hidden_discovery_shows_a_hidden_layer_in_one_dirty_undo_step(win, tmp_path):
    item = plant(win, "Hazel", "2024-04-01", "2027-03-01")
    layer = win.canvas_scene.active_layer
    item.layer_id = layer.id
    win.canvas_scene.update_layer_visibility(layer.id, False)
    win._project_manager.save(win.canvas_scene, tmp_path / "hidden.ogp")
    scrub(win, 2028, 6)
    manager = win.canvas_view.command_manager
    before = len(manager._undo_stack)
    win._sun_toolbar._populate_hidden()
    win._sun_toolbar._hidden_menu.actions()[0].trigger()
    assert layer.visible and item.isVisible() and item.isSelected()
    assert len(manager._undo_stack) == before + 1
    assert win._project_manager.is_dirty
    manager.undo()
    assert not layer.visible and not item.isVisible()
    manager.redo()
    assert layer.visible and item.isVisible()


def test_layer_changes_marquee_and_undo_do_not_resurrect_hidden_plants(win):
    item = plant(win, "Future", "2028-05-01")
    layer = win.canvas_scene.active_layer
    item.layer_id = layer.id
    win.canvas_scene.update_layer_visibility(layer.id, False)
    win.canvas_scene.update_layer_visibility(layer.id, True)
    assert not item.isVisible()
    from open_garden_planner.core.tools.select_tool import SelectTool

    tool = SelectTool(win.canvas_view)
    event = QMouseEvent(QMouseEvent.Type.MouseButtonRelease, QPointF(),
                        Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton,
                        Qt.KeyboardModifier.NoModifier)
    tool._select_items_in_box(QRectF(0, 0, 2000, 2000), True, event)
    assert not item.isSelected()
    change_lifetime_date(item, "planting_date", "2024-04-01")
    assert item.isVisible()
    win.canvas_view.command_manager.undo()
    assert not item.isVisible()
    before = len(win.canvas_view.command_manager._undo_stack)
    with pytest.raises(ValueError):
        change_lifetime_date(item, "removal_date", "2020-01-01")
    assert len(win.canvas_view.command_manager._undo_stack) == before
    assert "removal_date" not in item.metadata["plant_instance"]


def test_group_with_only_absent_plants_has_no_selectable_ghost(win):
    from open_garden_planner.ui.canvas.items.group_item import GroupItem

    item = plant(win, "Future", "2028-05-01")
    group = GroupItem()
    win.canvas_scene.addItem(group)
    group.addToGroup(item)
    win.canvas_scene.refresh_timeline()
    assert not item.isVisible() and not group.isVisible()
    group.setSelected(True)
    assert not group.isSelected()
    scrub(win, 2029, 1)
    assert group.isVisible() and item.isVisible()
    scrub(win, 2026, 1)
    assert not group.isVisible() and not item.isVisible()


def test_api_retains_absent_plants_and_names_the_shared_date(win):
    item = plant(win, "Future", "2028-05-01")
    snapshot = win._project_manager.snapshot_dict(win.canvas_scene)
    summary = plan_summary_from_snapshot(snapshot)
    objects = list_objects(snapshot)
    assert summary.as_of_date == "2026-06-01" and summary.plant_count == 1
    assert objects[0].item_id == str(item.item_id)
    assert objects[0].present is False and objects[0].as_of_date == "2026-06-01"


def test_presence_fields_survive_real_mcp_transport(win, qtbot):
    from tests.integration.test_agent_api_lifecycle import _run, _server

    plant(win, "Future", "2028-05-01")
    server = _server(win)

    async def body(ctx):
        http_client, client_session, url = ctx
        async with http_client(url) as (read, write, _), client_session(read, write) as session:
            await session.initialize()
            summary = await session.call_tool("get_plan_summary", {})
            objects = await session.call_tool("list_objects", {})
            assert not summary.isError and not objects.isError
            assert summary.structuredContent["as_of_date"] == "2026-06-01"
            assert objects.structuredContent["result"][0]["present"] is False
            assert objects.structuredContent["result"][0]["as_of_date"] == "2026-06-01"

    try:
        _run(server, body, qtbot)
    finally:
        server.stop()


def test_absent_plants_do_not_produce_agent_companion_warnings(win, qtbot):
    from tests.integration.test_agent_api_lifecycle import _run, _server

    bed = RectangleItem(100, 100, 1000, 1000, object_type=ObjectType.GARDEN_BED)
    win.canvas_scene.addItem(bed)
    item = plant(win, "Potato", "2024-01-01", "2026-01-01")
    item._parent_bed_id = bed.item_id
    server = _server(win)

    async def body(ctx):
        http_client, client_session, url = ctx
        async with http_client(url) as (read, write, _), client_session(read, write) as session:
            await session.initialize()
            result = await session.call_tool("check_placement", {"species_key": "Tomato", "bed_id": str(bed.item_id)})
            assert not result.isError
            assert result.structuredContent["antagonists_present"] == []
            explicit = await session.call_tool("check_placement", {"species_key": "Tomato", "bed_id": str(bed.item_id), "bed_plants": ["Potato"]})
            assert explicit.structuredContent["antagonists_present"]
    try:
        _run(server, body, qtbot)
    finally:
        server.stop()


def test_task_soil_warnings_use_reference_presence_even_when_scrubbed_elsewhere(win):
    from open_garden_planner.models.soil_test import SoilTestHistory, SoilTestRecord
    from open_garden_planner.services.task_generator import (
        build_plan_state,
        generate_actionable_for_surface,
    )

    bed = RectangleItem(100, 100, 1000, 1000, object_type=ObjectType.GARDEN_BED)
    win.canvas_scene.addItem(bed)
    item = plant(win, "Removed plant", "2024-01-01", "2026-01-01")
    item._parent_bed_id = bed.item_id
    bed._child_item_ids = [item.item_id]
    item.metadata["plant_species"].update(ph_min=5.0, ph_max=6.0)
    win._project_manager.set_soil_test_history(str(bed.item_id), SoilTestHistory(
        target_id=str(bed.item_id), records=[SoilTestRecord(date="2025-01-01", ph=8.0)]))
    scrub(win, 2025, 6)  # The displayed plant is present, but the reminder day is later.
    state = build_plan_state(win.canvas_scene, win._project_manager,
                             soil_service=win._soil_service, today=date(2026, 6, 1))
    assert not any(t.task_type == "soil_mismatch" for t in generate_actionable_for_surface(state))
    historical = build_plan_state(win.canvas_scene, win._project_manager,
                                  soil_service=win._soil_service, today=date(2025, 6, 1))
    assert any(t.task_type == "soil_mismatch" for t in generate_actionable_for_surface(historical))


def test_new_document_resets_hidden_count_and_scrubber_bounds(win):
    plant(win, "Future", "2090-05-01", "2091-03-01")
    win.canvas_scene.refresh_timeline()
    assert win._sun_toolbar._hidden_button.isEnabled()
    win._new_project_document(width_cm=5000, height_cm=3000)
    assert win._sun_toolbar._hidden_button.text().startswith("0 ")
    assert not win._sun_toolbar._hidden_button.isEnabled()
    assert win._sun_toolbar._month_slider.maximum() < month_number(date(2090, 1, 1))


def test_fresh_gui_and_agent_plants_use_the_active_date(win):
    from open_garden_planner.ui.plant_creation import build_species_plant

    win._sun_toolbar._date_edit.setDate(QDate(2025, 6, 1))
    item = build_species_plant(win.canvas_scene, QPointF(400, 400), {
        "scientific_name": "Malus domestica", "common_name": "Apple"})
    win.canvas_scene.addItem(item)
    assert item.metadata["plant_instance"]["planting_date"] == "2025-06-01"
    assert item.isVisible()
    result = call_op(
        win, "create_object",
        object_type="TREE",
        x=700,
        y=700,
        width=None,
        height=None,
        radius=50,
        name="Agent tree",
        species=None,
    )
    snapshot = win._project_manager.snapshot_dict(win.canvas_scene)
    agent_tree = next(obj for obj in snapshot["objects"] if obj["item_id"] == result["item_id"])
    assert agent_tree["metadata"]["plant_instance"]["planting_date"] == "2025-06-01"
    assert agent_tree["present"]


def test_season_copy_retains_date_absent_plants_when_requested(win, tmp_path):
    plant(win, "Future", "2028-05-01", "2029-03-01")
    annual = CircleItem(700, 400, 30, object_type=ObjectType.PERENNIAL, name="Annual",
                        metadata={"plant_instance": {"planting_date": "2028-05-01"}})
    win.canvas_scene.addItem(annual)
    win._project_manager.save(win.canvas_scene, tmp_path / "2026.ogp")
    win._project_manager.create_new_season(win.canvas_scene, 2027, tmp_path / "2027.ogp", keep_plants=True)
    copied = json.loads((tmp_path / "2027.ogp").read_text(encoding="utf-8"))
    assert copied["season_year"] == 2027
    assert len(copied["objects"]) == 2
    tree = next(obj for obj in copied["objects"] if obj["name"] == "Future")
    assert tree["metadata"]["plant_instance"]["removal_date"] == "2029-03-01"
    win._project_manager.create_new_season(win.canvas_scene, 2028, tmp_path / "2028.ogp", keep_plants=False)
    remaining = json.loads((tmp_path / "2028.ogp").read_text(encoding="utf-8"))["objects"]
    assert [obj["name"] for obj in remaining] == ["Future"]  # woody plants always carry over


def test_spacing_and_companion_use_visible_set(win):
    a = plant(win, "Tomato", "2024-01-01")
    b = plant(win, "Potato", "2028-01-01", x=420)
    a.metadata["plant_species"]["common_name"] = "Tomato"
    b.metadata["plant_species"]["common_name"] = "Potato"
    win._update_spacing_overlaps()
    win._update_companion_highlights()
    assert a._spacing_overlap != "overlap" and not a._antagonist_warning
    scrub(win, 2029, 1)
    assert a._spacing_overlap == "overlap" and a._antagonist_warning
    scrub(win, 2026, 1)
    assert a._spacing_overlap != "overlap" and not a._antagonist_warning


def test_png_svg_dxf_and_pdf_use_current_presence(win, tmp_path):
    import ezdxf
    from PyQt6.QtCore import QSize
    from PyQt6.QtPdf import QPdfDocument

    from open_garden_planner.services.dxf_service import DxfExportService
    from open_garden_planner.services.export_service import ExportService
    from open_garden_planner.services.pdf_report_service import PdfReportOptions, PdfReportService

    visible = plant(win, "Present", "2024-01-01")
    absent = plant(win, "Absent", "2028-01-01", x=1000)
    for item in (visible, absent):
        item.fill_color = QColor("#ff0000")
        item.setBrush(QColor("#ff0000"))
    png, svg, dxf, pdf = (tmp_path / f"view.{ext}" for ext in ("png", "svg", "dxf", "pdf"))
    ExportService.export_to_png(win.canvas_scene, png)
    ExportService.export_to_svg(win.canvas_scene, svg)
    DxfExportService.export(win.canvas_scene, dxf)
    circles = list(ezdxf.readfile(dxf).modelspace().query("CIRCLE"))
    assert len(circles) == 1
    assert circles[0].dxf.center.x == 400
    assert png.stat().st_size > 1000 and svg.stat().st_size > 1000
    from PyQt6.QtGui import QImage, QPainter
    from PyQt6.QtSvg import QSvgRenderer

    png_image = QImage(str(png))
    svg_image = QImage(1000, 600, QImage.Format.Format_RGB32)
    svg_image.fill(Qt.GlobalColor.white)
    painter = QPainter(svg_image)
    QSvgRenderer(str(svg)).render(painter)
    painter.end()
    def pixel_at(image, x, y):
        return image.pixelColor(round(x / win.canvas_scene.width_cm * image.width()),
                                round((1 - y / win.canvas_scene.height_cm) * image.height()))
    for image in (png_image, svg_image):
        assert pixel_at(image, 400, 400) != win.canvas_scene.CANVAS_COLOR
        assert pixel_at(image, 1000, 400) == win.canvas_scene.CANVAS_COLOR
    # Real fonts: the session's `ui_font_family` fixture registers the Windows
    # faces on the offscreen platform (PF-TST-26, #562/#573), so the report's
    # Arial face resolves here instead of this test registering it globally.
    PdfReportService.generate(win.canvas_scene, PdfReportOptions(), pdf)
    doc = QPdfDocument(None)
    assert doc.load(str(pdf)) == QPdfDocument.Error.None_
    text = "\n".join(doc.getAllText(i).text() for i in range(doc.pageCount()))
    # PDF text selection may place line breaks between glyphs, despite correct
    # visual layout (also rendered below). Normalize whitespace only.
    text = "".join(text.split())
    assert "Planasof2026-06-01" in text and "Present" in text and "Absent" not in text
    assert not doc.render(0, QSize(500, 400)).isNull()
    doc.close()
    assert visible.isVisible() and not absent.isVisible()


def test_explicit_api_layer_render_cannot_resurrect_a_date_absent_plant(win):
    from open_garden_planner.agent_api.render import _hidden_layers_not_in

    item = plant(win, "Future", "2028-05-01")
    item.layer_id = win.canvas_scene.active_layer.id
    layer_id = str(item.layer_id)
    with _hidden_layers_not_in(win.canvas_scene, [layer_id]):
        assert not item.isVisible()
    assert not item.isVisible()


def test_a_new_date_tells_qt_about_a_plants_rect_while_it_is_still_the_old_one(win, monkeypatch):
    """A plant's bounding rect follows the plan date, and Qt's index takes an item out of the
    leaves of the rect it has at ``prepareGeometryChange``. Told after the date moved, the leaves
    of the old rect keep the item, and they dangle once it is gone (PF-CAN-43)."""
    apple = plant(win, "Apple", "2026-04-01")
    apple.metadata["plant_instance"]["current_spread_cm"] = 100
    win.canvas_scene.refresh_timeline()
    before = apple.boundingRect()
    announced = []
    original = CircleItem.prepareGeometryChange

    def spy(item):
        announced.append(item.boundingRect())
        original(item)

    monkeypatch.setattr(CircleItem, "prepareGeometryChange", spy)
    win._sim_clock.set_date(date(2031, 6, 1))
    assert apple.boundingRect() != before, "the date really moves this plant's rect"
    assert announced, "and Qt heard about it"
    assert announced[0] == before, "while the rect was still the old one"


OPEN_AFTER_A_NEW_DATE = """
import sys
from datetime import date, datetime
from pathlib import Path
from PyQt6.QtCore import QEventLoop, QTimer
from PyQt6.QtWidgets import QApplication
app = QApplication(sys.argv[:1])
from open_garden_planner.app.application import GardenPlannerApp
GardenPlannerApp._show_welcome_dialog = lambda _self: None
GardenPlannerApp._confirm_discard_changes = lambda _self: True

def pump(ms):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()

window = GardenPlannerApp()
window.resize(1100, 700)
window.show()
plan = sys.argv[1]
window._project_manager.load(window.canvas_scene, Path(plan))
clock = window._sim_clock
clock.set_datetime(datetime(2026, 6, 21, 15, 0))
pump(200)
clock.set_date(date(2026, 9, 1))
pump(100)
clock.set_date(date(2026, 6, 21))
pump(100)
window._load_project_file(plan, as_template=True)
pump(1500)
print("survived", flush=True)
window._workspace.shutdown()
window.close()
pump(100)
"""


def test_opening_a_plan_after_the_date_moved_does_not_crash(tmp_path):
    """The whole chain, in a child of its own, because the failure takes the process down:
    Qt aborted or read a dangling pointer in the next paint, 2 of 2 on v1.36.0. A year's
    time-lapse moves the date for the user, and the next plan opened was the crash."""
    from tests.integration.quick3d_render_support import REPO, isolated_env

    done = subprocess.run(
        [sys.executable, "-c", OPEN_AFTER_A_NEW_DATE,
         str(REPO / "tests" / "fixtures" / "plans" / "bench_small.ogp")],
        env=isolated_env(tmp_path, QT_QPA_PLATFORM="offscreen"), capture_output=True, text=True,
        timeout=180, cwd=tmp_path, check=False)
    assert done.returncode == 0, f"exit {done.returncode}\n{done.stderr[-1500:]}"
    assert "survived" in done.stdout
