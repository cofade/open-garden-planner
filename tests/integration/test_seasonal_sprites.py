"""The plan clock drives the pictures of the plan (#839)."""

from datetime import date

import pytest
from PyQt6.QtCore import QRectF, Qt
from PyQt6.QtGui import QImage, QPainter

from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.core.plan_timeline import month_number
from open_garden_planner.services.scene_rendering import render_scene_region
from open_garden_planner.ui.canvas.items.circle_item import CircleItem
from tests.example_specs import SPECS
from tests.integration.test_pdf_report_pages import _channels, _pdf_page


@pytest.fixture
def window(qtbot, monkeypatch):
    from open_garden_planner.app.application import GardenPlannerApp

    win = GardenPlannerApp()
    monkeypatch.setattr(win, "_confirm_discard_changes", lambda: True)
    qtbot.addWidget(win)
    win.canvas_scene.set_shadows_enabled(False)
    win.canvas_scene.set_spacing_circles_visible(False)
    return win


def _tree(window, species):
    item = CircleItem(400, 400, 150, object_type=ObjectType.TREE)
    item.plant_species = species
    item.metadata["plant_species"] = {"common_name": species}
    item.set_global_labels_visible(False)
    window.canvas_scene.addItem(item)
    return item


def _picture(scene):
    image = QImage(384, 384, QImage.Format.Format_RGB32)
    image.fill(Qt.GlobalColor.white)
    with QPainter(image) as painter:
        render_scene_region(scene, painter, QRectF(image.rect()), QRectF(208, 208, 384, 384))
    return image


@pytest.mark.parametrize(("species", "evergreen"), [("Apple", False), ("Pine", True)])
def test_scrub_mature_tree_in_place(window, species, evergreen):
    tree = _tree(window, species)
    scene = window.canvas_scene
    footprint = tree.rect()
    slider = window._sun_toolbar._month_slider
    slider.setValue(month_number(date(2026, 6, 1)))
    summer = _picture(scene)
    scene.is_animating_timeline = True
    slider.setValue(month_number(date(2026, 12, 1)))
    assert scene.drawn_plan_date.month == 12
    winter = _picture(scene)
    assert (winter == summer) is evergreen
    slider.setValue(month_number(date(2026, 6, 1)))
    assert _picture(scene) == summer
    assert tree.scene() is scene and tree.rect() == footprint


@pytest.mark.parametrize("slug", sorted(SPECS))
def test_every_example_matches_forge_on_four_days(qtbot, slug):
    from open_garden_planner.core.phenology import (
        RIPENESS_PROGRESS_FROM,
        evaluate_phenology_for_records,
        plan_latitude,
    )
    from open_garden_planner.core.plant_renderer import is_plant_type
    from open_garden_planner.core.project import ProjectManager
    from open_garden_planner.core.sim_clock import SimClock
    from open_garden_planner.services.example_library import BUNDLED_EXAMPLES
    from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
    from open_garden_planner.ui.view3d.snapshot import snapshot_records

    scene, manager, clock = CanvasScene(), ProjectManager(), SimClock()
    scene.bind_plan_clock(clock)
    manager.location_changed.connect(scene.set_plant_location)
    manager.load(scene, BUNDLED_EXAMPLES / f"{slug}.ogp", as_template=True)
    location = manager.location or {}
    latitude = plan_latitude(location)
    plants = {str(item.item_id): item for item in scene.items()
              if isinstance(item, CircleItem) and is_plant_type(item.object_type)}
    assert plants
    for month in (4, 6, 9, 12):
        day = date(2026, month, 21)
        clock.set_date(day)
        scene.refresh_timeline()
        records = snapshot_records(scene, day, latitude_deg=latitude)
        states = evaluate_phenology_for_records(
            list(records.values()), day, latitude_deg=latitude, frost_dates=location.get("frost_dates"))
        assert set(states) == {key for key, plant in plants.items() if plant.isVisible()}
        for key, state in states.items():
            sprite = plants[key]._plant_season()
            assert (sprite.foliage, sprite.bloom, sprite.fruit) == (
                state.leaf_density > 0, state.bloom > 0, state.ripeness > RIPENESS_PROGRESS_FROM
            ), (slug, day, plants[key].plant_species)
    scene.clear()


def test_location_and_specimen_change_on_same_day(window):
    tree = _tree(window, "Apple")
    window._sim_clock.set_date(date(2026, 12, 21))
    winter = _picture(window.canvas_scene)
    window._project_manager.set_location({"latitude": -35, "longitude": 149})
    assert tree._plant_season().foliage
    assert _picture(window.canvas_scene) != winter
    window._project_manager.set_location(None)
    assert _picture(window.canvas_scene) == winter
    tree.metadata["plant_instance"] = {"traits3d_override": {"deciduous": False}}
    assert tree._plant_season().foliage


def test_first_frost_anchor_and_independent_bloom(window):
    plant = _tree(window, "Tomato")
    plant.metadata["plant_species"] = {
        "anchor": "first_frost", "harvest_start": -2, "harvest_end": -1,
        "traits3d_override": {"bloom_months": [9]},
    }
    window._sim_clock.set_date(date(2026, 9, 21))
    assert plant._plant_season().bloom and not plant._plant_season().fruit
    window._project_manager.set_location({"frost_dates": {"first_fall_frost": "10-01"}})
    assert plant._plant_season().bloom and plant._plant_season().fruit
    window._sim_clock.set_date(date(2026, 9, 17))
    assert not plant._plant_season().fruit  # zero opacity on the first day
    window._sim_clock.set_date(date(2026, 9, 18))
    assert plant._plant_season().fruit
    window._sim_clock.set_date(date(2026, 9, 25))
    assert plant._plant_season().bloom and not plant._plant_season().fruit

    # A finite offset in a saved species can overflow when converted to days.
    # No frost anchor can put that window on a representable day.
    plant.metadata["plant_species"].update(harvest_start=1e308, harvest_end=1e308)
    assert not plant._plant_season().fruit


def test_dormant_tulip_keeps_its_place_without_a_woody_crown(window):
    plant = CircleItem(400, 400, 150, object_type=ObjectType.PERENNIAL)
    plant.plant_species = "Tulip"
    window.canvas_scene.addItem(plant)
    window._sim_clock.set_date(date(2026, 4, 15))
    assert plant._plant_season().bloom and plant._plant_season().foliage
    window._sim_clock.set_date(date(2026, 9, 15))
    season = plant._plant_season()
    assert plant.isVisible() and season.dormant and not season.foliage and not season.bloom
    assert _pigments(_picture(window.canvas_scene))[0] == 0


def _pigments(image):
    blue, green, red = _channels(image).astype("int16").transpose(2, 0, 1)
    # Measure after the TREE fill wash. On a pink petal the blue channel
    # ends up just below green, while on the red fruit it is much lower.
    return (int(((green > red + 25) & (green > blue + 25)).sum()),
            int(((red > green + 50) & (red > blue + 50)).sum()),
            int(((red > green + 25) & (blue > green - 12)).sum()))


def test_apple_layers_are_visible_in_their_own_windows(window):
    _tree(window, "Apple")

    def pigments(month):
        window._sim_clock.set_date(date(2026, month, 15))
        return _pigments(_picture(window.canvas_scene))

    assert pigments(4)[2] > 300  # pink blossom
    green, red, pink = pigments(6)
    assert green > 10000 and red == pink == 0
    assert pigments(9)[1] > 300  # red apples
    assert pigments(12)[0] == 0


def test_cactus_flower_is_separate_from_its_evergreen_body(window):
    plant = _tree(window, "Cactus")
    window._sim_clock.set_date(date(2026, 12, 21))
    green, _, pink = _pigments(_picture(window.canvas_scene))
    assert green > 1000 and pink == 0
    plant.metadata["plant_instance"] = {"traits3d_override": {"bloom_months": [7]}}
    window._sim_clock.set_date(date(2026, 7, 15))
    assert _pigments(_picture(window.canvas_scene))[2] > 100


@pytest.mark.parametrize("month", [6, 12])
def test_print_and_export_keep_canvas_foliage(window, tmp_path, month):
    from PyQt6.QtPrintSupport import QPrinter
    from PyQt6.QtSvg import QSvgRenderer

    from open_garden_planner.services.export_service import ExportService
    from open_garden_planner.services.pdf_report_service import PdfReportOptions, PdfReportService
    from open_garden_planner.ui.dialogs.print_dialog import GardenPrintManager, default_page_layout

    scene = window.canvas_scene
    scene.resize_canvas(800, 800)
    _tree(window, "Apple")
    window._sim_clock.set_date(date(2026, month, 21))
    png, svg, pdf, printed = [tmp_path / name for name in ("a.png", "a.svg", "a.pdf", "print.pdf")]
    ExportService.export_to_png(scene, png)
    ExportService.export_to_svg(scene, svg)
    vector = QImage(800, 800, QImage.Format.Format_RGB32)
    vector.fill(Qt.GlobalColor.white)
    with QPainter(vector) as painter:
        QSvgRenderer(str(svg)).render(painter)
    PdfReportService.generate(scene, PdfReportOptions(include_cover=False), pdf)
    printer = QPrinter(QPrinter.PrinterMode.HighResolution)
    printer.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
    printer.setOutputFileName(str(printed))
    printer.setPageLayout(default_page_layout())
    manager = GardenPrintManager(scene, project_name="Plan")
    manager.configure(scale_denominator=0, include_grid=False, include_labels=False, include_legend=False)
    manager._render_to_printer(printer)
    del printer
    for picture in (_picture(scene), QImage(str(png)), vector, _pdf_page(pdf, 0), _pdf_page(printed, 0)):
        # Only the centred tree. The report footer is green in every season.
        picture = picture.copy(picture.width() // 4, picture.height() // 4,
                               picture.width() // 2, picture.height() // 2)
        green, _, _ = _pigments(picture)
        assert (green > 1000) == (month == 6)
        if month == 12:
            blue, green, red = _channels(picture).astype("int16").transpose(2, 0, 1)
            assert ((red > green + 8) & (green > blue + 20)).sum() > 300  # branches
