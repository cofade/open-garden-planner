"""The plan clock drives the pictures of the plan (#839)."""

from dataclasses import replace
from datetime import date
from functools import lru_cache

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


def test_animated_mature_tree_only_updates_at_a_layer_change(window, monkeypatch):
    tree = _tree(window, "Apple")
    scene = window.canvas_scene
    window._sim_clock.set_date(date(2026, 6, 15))
    _picture(scene)
    scene.is_animating_timeline = True
    updates = []
    original = tree.update

    def update(*args):
        updates.append(scene.drawn_plan_date)
        original(*args)

    monkeypatch.setattr(tree, "update", update)
    for day in (date(2026, 6, 16), date(2026, 9, 15), date(2026, 9, 16), date(2026, 12, 21)):
        window._sim_clock.set_date(day)
    assert updates == [date(2026, 9, 15), date(2026, 12, 21)]


def test_override_replacement_does_not_compare_recipe_contents(window):
    class Recipe(dict):
        def __eq__(self, other):
            raise AssertionError("recipe cache keys must compare by identity")

    tree = _tree(window, "Apple")
    window._sim_clock.set_date(date(2026, 12, 21))
    tree.metadata["plant_instance"] = {"traits3d_override": Recipe(deciduous=False)}
    assert tree._plant_season().foliage
    tree.metadata["plant_instance"]["traits3d_override"] = Recipe(deciduous=True)
    assert not tree._plant_season().foliage


def test_sparse_autumn_leaves_differ_from_bud_break(window):
    tree = _tree(window, "Apple")
    window._sim_clock.set_date(date(2026, 3, 18))
    assert tree._plant_season().sparse
    assert _pigments(_picture(window.canvas_scene))[0] > 100
    window._sim_clock.set_date(date(2026, 11, 18))
    assert tree._plant_season().sparse
    autumn = _picture(window.canvas_scene)
    assert _pigments(autumn)[0] == 0
    window._sim_clock.set_date(date(2026, 12, 21))
    assert _picture(window.canvas_scene) != autumn


def test_custom_blossom_hue_outside_shared_palette_keeps_species_layer(window):
    tree = _tree(window, "Apple")
    tree.metadata["plant_instance"] = {"traits3d_override": {"blossom_spec": "blue"}}
    window._sim_clock.set_date(date(2026, 4, 15))
    assert _pigments(_picture(window.canvas_scene))[2] > 300


@lru_cache(maxsize=256)
def _forged_parts(ref, override):
    from open_garden_planner.core.plant_forge import LOD0, forge_plant

    # One full-detail specimen per recipe. Neither the season nor the plan
    # item's rotation changes which organs its geometry provides.
    parts = forge_plant(ref, 180, 90, lod=LOD0, cache=None, traits_override_json=override)
    return {p.name for p in parts if p.mesh.triangle_count}


@lru_cache(maxsize=512)
def _visible_accents(ref, season):
    from open_garden_planner.core.plant_renderer import _draw_plant, _get_renderer, _sprite_path

    renderer = _get_renderer(_sprite_path(ref))
    assert renderer is not None

    def draw(layers):
        image = QImage(96, 96, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(Qt.GlobalColor.transparent)
        with QPainter(image) as painter:
            _draw_plant(painter, QRectF(image.rect()), renderer, 0, layers)
        return image

    full = draw(season)
    return full != draw(replace(season, bloom=False)), full != draw(replace(season, fruit=False))


@pytest.mark.parametrize("slug", sorted(SPECS))
def test_every_example_matches_forge_on_four_days(qtbot, slug):
    from open_garden_planner.core.phenology import (
        RIPENESS_PROGRESS_FROM,
        evaluate_phenology_for_records,
        plan_latitude,
    )
    from open_garden_planner.core.plant_forge import FLOWER_PART, FRUIT_PART
    from open_garden_planner.core.plant_renderer import (
        _resolve_svg_path,
        _sprite_path,
        is_plant_type,
    )
    from open_garden_planner.core.project import ProjectManager
    from open_garden_planner.core.scene3d.builders.plants import plant_sprite
    from open_garden_planner.core.scene3d.record import PARAM_TRAITS3D_OVERRIDE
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
            plant = plants[key]
            sprite = plant._plant_season()
            record = records[key]
            ref = plant_sprite(record)
            assert _resolve_svg_path(plant.object_type, plant.plant_species, plant.plant_category) == _sprite_path(ref)
            parts = _forged_parts(ref, record.params.get(PARAM_TRAITS3D_OVERRIDE, ""))
            expected = (FLOWER_PART in parts and state.bloom > 0,
                        FRUIT_PART in parts and state.ripeness > RIPENESS_PROGRESS_FROM)
            assert sprite.foliage == (state.leaf_density > 0)
            assert _visible_accents(ref, sprite) == expected, (slug, day, ref, parts)
            assert (sprite.bloom, sprite.fruit) == expected, (slug, day, ref, parts)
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
    plant = _tree(window, "Apple")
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


@pytest.mark.parametrize("species", ["Eggplant", "Pumpkin", "Squash", "Bean", "Oak", "Cactus"])
def test_bloom_months_alone_cannot_create_flowers(window, species):
    plant = _tree(window, species)
    plant.metadata["plant_instance"] = {"traits3d_override": {"bloom_months": [7]}}
    window._sim_clock.set_date(date(2026, 7, 15))
    season = plant._plant_season()
    assert not season.bloom and not season.blossom


@pytest.mark.parametrize(("species", "stem"), [("Tomato", "tomato"), ("Pepper", "pepper")])
def test_tomato_and_pepper_flower_before_fruit_and_hold_fruit_until_frost(window, species, stem):
    """#1311: the recipes now model blossoms, so both views show the May-June stage,
    July flowers and fruit together, and the ripe crop through the first fall frost."""
    from open_garden_planner.core.plant_art import SpriteRef
    from open_garden_planner.core.plant_forge import FLOWER_PART, FRUIT_PART

    plant = _tree(window, species)
    window._project_manager.set_location({
        "latitude": 52.52, "longitude": 13.405,
        "frost_dates": {"last_spring_frost": "04-17", "first_fall_frost": "11-18"},
    })
    ref = SpriteRef("species", stem)
    assert {FLOWER_PART, FRUIT_PART} <= _forged_parts(ref, "")
    expected = {
        (5, 21): (True, False) if stem == "tomato" else (False, False),
        (6, 21): (True, False),
        (7, 21): (True, True),
        (9, 21): (False, True),
        (11, 18): (False, True),
        (11, 19): (False, False),
    }
    seasons = {}
    for month, day in expected:
        window._sim_clock.set_date(date(2026, month, day))
        season = seasons[(month, day)] = plant._plant_season()
        assert (season.bloom, season.fruit) == expected[(month, day)], (stem, month, day, season)
    for key in ((6, 21), (7, 21), (9, 21)):
        assert _visible_accents(ref, seasons[key]) == expected[key], (stem, key)


def test_family_garden_tomato_and_pepper_follow_bloom_and_frost_calendar(qtbot) -> None:
    """#1311 end to end on the issue's bundled plan: the species metadata harvest
    windows and Berlin frost dates drive the blossom then fruit stages in both views."""
    from open_garden_planner.core.phenology import (
        RIPENESS_PROGRESS_FROM,
        evaluate_phenology_for_records,
        plan_latitude,
    )
    from open_garden_planner.core.plant_renderer import is_plant_type
    from open_garden_planner.core.project import ProjectManager
    from open_garden_planner.core.scene3d.builders.plants import plant_sprite
    from open_garden_planner.core.sim_clock import SimClock
    from open_garden_planner.services.example_library import BUNDLED_EXAMPLES
    from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
    from open_garden_planner.ui.view3d.snapshot import snapshot_records

    scene, manager, clock = CanvasScene(), ProjectManager(), SimClock()
    scene.bind_plan_clock(clock)
    manager.location_changed.connect(scene.set_plant_location)
    manager.load(scene, BUNDLED_EXAMPLES / "family-garden.ogp", as_template=True)
    location = manager.location or {}
    latitude = plan_latitude(location)
    frost = location.get("frost_dates")
    plants = {
        str(item.item_id): item for item in scene.items()
        if isinstance(item, CircleItem) and is_plant_type(item.object_type)
    }
    expected = {
        (5, 21): {"tomato": (True, False), "pepper": (False, False)},
        (6, 21): {"tomato": (True, False), "pepper": (True, False)},
        (7, 21): {"tomato": (True, True), "pepper": (True, True)},
        (9, 21): {"tomato": (False, True), "pepper": (False, True)},
        (11, 18): {"tomato": (False, True), "pepper": (False, True)},
        (11, 19): {"tomato": (False, False), "pepper": (False, False)},
    }
    seen: set[str] = set()
    for (month, day), by_species in expected.items():
        current = date(2026, month, day)
        clock.set_date(current)
        scene.refresh_timeline()
        records = snapshot_records(scene, current, latitude_deg=latitude)
        states = evaluate_phenology_for_records(
            list(records.values()), current, latitude_deg=latitude, frost_dates=frost,
        )
        for key, record in records.items():
            sprite = plant_sprite(record)
            if sprite is None or sprite.name not in ("tomato", "pepper"):
                continue
            stem = sprite.name
            seen.add(stem)
            bloom, fruit = by_species[stem]
            state = states[key]
            season = plants[key]._plant_season()
            assert (season.bloom, season.fruit) == (bloom, fruit), (stem, current, season)
            assert (state.bloom > 0) == bloom, (stem, current, state.bloom)
            assert (state.ripeness > RIPENESS_PROGRESS_FROM) == fruit, (stem, current, state.ripeness)
            if month == 7:
                expected_ripeness = 0.71071 if stem == "tomato" else 0.66786
                assert state.ripeness == pytest.approx(expected_ripeness, abs=1e-5), (stem, state)
    assert seen == {"tomato", "pepper"}
    scene.clear()


def test_cactus_flower_stays_in_identification_picture(window):
    from open_garden_planner.core.plant_renderer import render_plant_pixmap

    icon = render_plant_pixmap(ObjectType.PERENNIAL, 300, species="Cactus")
    assert icon is not None and _pigments(icon.toImage())[2] > 100
    plant = _tree(window, "Cactus")
    window._sim_clock.set_date(date(2026, 12, 21))
    green, _, pink = _pigments(_picture(window.canvas_scene))
    assert green > 1000 and pink == 0
    plant.metadata["plant_instance"] = {"traits3d_override": {"bloom_months": [7]}}
    window._sim_clock.set_date(date(2026, 7, 15))
    assert _pigments(_picture(window.canvas_scene))[2] == 0


@pytest.mark.parametrize("empty", ["viewbox", "layer"])
def test_empty_svg_bounds_draw_nothing(qtbot, empty):
    from open_garden_planner.core.plant_renderer import _draw_layer

    class EmptyLayer:
        def viewBoxF(self):
            return QRectF() if empty == "viewbox" else QRectF(0, 0, 100, 100)

        def boundsOnElement(self, name):
            return QRectF() if empty == "layer" else QRectF(10, 10, 10, 10)

        def render(self, *args):
            pytest.fail("an empty layer must never be fitted to the whole plant")

    _draw_layer(None, QRectF(0, 0, 50, 50), EmptyLayer(), "bloom")


@pytest.mark.parametrize("month", [4, 6, 9, 12])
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
        green, red_pixels, pink = _pigments(picture)
        assert (green > 1000) == (month != 12)
        if month == 4:
            assert pink > 100
        if month == 9:
            assert red_pixels > 100
        if month == 12:
            blue, green, red = _channels(picture).astype("int16").transpose(2, 0, 1)
            assert ((red > green + 8) & (green > blue + 20)).sum() > 300  # branches
