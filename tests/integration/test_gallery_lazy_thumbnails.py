"""Gallery thumbnails are rendered on first use, and stay correct (#1057).

Building the 11 toolbar categories used to render 130 SVG thumbnails per main
window, 76 % of one window build. The sprite pictures are now deferred: an item
renders its picture the first time it is read, and a dropdown tile reads it the
first time it is shown. These tests pin that

- a window build renders no sprite thumbnail at all,
- the first open of a dropdown renders exactly its own tiles, with the same
  pixels the eager build produced,
- a theme switch before or after the first open shows the right pictures
  (themed icons re-tint, sprite art does not change),
- a language switch shows the same pictures under the translated names, and
  the global search renders the thumbnails of its results.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QImage, QPixmap
from PyQt6.QtWidgets import QApplication

from open_garden_planner.core.furniture_renderer import (
    _FURNITURE_DIR,
    _FURNITURE_FILES,
    _INFRASTRUCTURE_DIR,
    _INFRASTRUCTURE_FILES,
)
from open_garden_planner.core.i18n import load_translator
from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.core.plant_renderer import (
    _CATEGORIES_DIR,
    _CATEGORY_FILES,
    _resolve_svg_path,
)
from open_garden_planner.ui import icons
from open_garden_planner.ui.theme import ThemeMode, apply_theme
from open_garden_planner.ui.widgets import gallery_data
from open_garden_planner.ui.widgets.category_dropdown import CategoryDropdown
from open_garden_planner.ui.widgets.category_toolbar import CategoryToolbar
from open_garden_planner.ui.widgets.gallery_data import (
    THUMB_SIZE,
    GalleryItem,
    all_items,
    render_svg_thumbnail,
)


@pytest.fixture
def svg_renders(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Every sprite render the gallery asks for, by file name."""
    calls: list[str] = []
    original = gallery_data.render_svg_thumbnail

    def counting(svg_path, size=THUMB_SIZE):
        calls.append(svg_path.name)
        return original(svg_path, size)

    monkeypatch.setattr(gallery_data, "render_svg_thumbnail", counting)
    return calls


@pytest.fixture
def light_theme(qapp: QApplication) -> Iterator[None]:
    apply_theme(qapp, ThemeMode.LIGHT)
    yield
    apply_theme(qapp, ThemeMode.LIGHT)


def _image(pixmap: QPixmap | None) -> QImage:
    assert pixmap is not None and not pixmap.isNull()
    return pixmap.toImage().convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)


def _tile_scaled(pixmap: QPixmap) -> QImage:
    """What a dropdown tile shows for ``pixmap`` (``_ThumbnailButton.update_thumbnail``)."""
    return _image(pixmap.scaled(
        THUMB_SIZE - 4, THUMB_SIZE - 4,
        Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation,
    ))


def _expected_sprite(item: GalleryItem) -> QPixmap:
    """The eager picture of a sprite item, rendered independently of the item."""
    if item.plant_category is not None:
        path = _CATEGORIES_DIR / f"{_CATEGORY_FILES[item.plant_category]}.svg"
    elif item.species:
        path = _resolve_svg_path(item.object_type, item.species)
    elif item.object_type in _FURNITURE_FILES:
        path = _FURNITURE_DIR / f"{_FURNITURE_FILES[item.object_type]}.svg"
    else:
        path = _INFRASTRUCTURE_DIR / f"{_INFRASTRUCTURE_FILES[item.object_type]}.svg"
    assert path is not None, item.name
    pixmap = render_svg_thumbnail(path)
    assert pixmap is not None, item.name
    return pixmap


def _dropdown(toolbar: CategoryToolbar, icon_name: str) -> tuple[int, CategoryDropdown]:
    index = next(i for i, c in enumerate(toolbar._categories) if c.icon_name == icon_name)
    return index, toolbar._category_dropdowns[index]


def _open(qtbot, toolbar: CategoryToolbar, icon_name: str) -> CategoryDropdown:
    index, dropdown = _dropdown(toolbar, icon_name)
    dropdown.show_below(toolbar._category_buttons[index])
    qtbot.waitExposed(dropdown)
    return dropdown


def _toolbar(qtbot) -> CategoryToolbar:
    toolbar = CategoryToolbar()
    qtbot.addWidget(toolbar)
    toolbar.show()
    return toolbar


class TestWindowBuildRendersNoSprite:
    def test_main_window_build_renders_no_sprite_thumbnail(self, qtbot, svg_renders) -> None:
        from open_garden_planner.app.application import GardenPlannerApp

        win = GardenPlannerApp()
        qtbot.addWidget(win)
        assert svg_renders == []
        deferred = [i for i in all_items(win.category_toolbar._categories)
                    if not i.thumbnail_rendered]
        # The sprite roster (categories, species, furniture, infrastructure, ...).
        assert len(deferred) >= 120

    def test_every_deferred_thumbnail_renders_on_read(self, qtbot) -> None:
        items = all_items(_toolbar(qtbot)._categories)
        for item in items:
            assert item.thumbnail is not None and not item.thumbnail.isNull(), item.name
            assert item.thumbnail_rendered


class TestFirstOpenRendersItsTiles:
    def test_first_open_renders_exactly_the_opened_category(
        self, qtbot, light_theme, svg_renders
    ) -> None:
        toolbar = _toolbar(qtbot)
        dropdown = _open(qtbot, toolbar, "tree")
        trees = toolbar._categories[_dropdown(toolbar, "tree")[0]].items
        assert len(svg_renders) == len(trees)
        for button in dropdown._buttons:
            assert button.thumbnail_loaded, button.item.name
            assert _image(button._thumb_label.pixmap()) == _tile_scaled(
                _expected_sprite(button.item)), button.item.name
        for other in toolbar._category_dropdowns:
            if other is not dropdown:
                assert not any(b.thumbnail_loaded for b in other._buttons)

    def test_second_open_renders_nothing_more(self, qtbot, light_theme, svg_renders) -> None:
        toolbar = _toolbar(qtbot)
        dropdown = _open(qtbot, toolbar, "flower")
        first = len(svg_renders)
        dropdown.close()
        _open(qtbot, toolbar, "flower")
        assert len(svg_renders) == first > 0

    @pytest.mark.parametrize("icon_name", ["furniture", "infrastructure", "garden_bed"])
    def test_furniture_and_bed_sprites_match_the_eager_picture(
        self, qtbot, light_theme, icon_name
    ) -> None:
        toolbar = _toolbar(qtbot)
        dropdown = _open(qtbot, toolbar, icon_name)
        checked = 0
        for button in dropdown._buttons:
            item = button.item
            in_sprites = item.object_type in _FURNITURE_FILES or item.object_type in (
                _INFRASTRUCTURE_FILES)
            if item.icon_name or not in_sprites or item.object_type in (
                    ObjectType.STRING_LIGHTS, ObjectType.PERGOLA):
                continue
            assert _image(button._thumb_label.pixmap()) == _tile_scaled(
                _expected_sprite(item)), item.name
            checked += 1
        assert checked > 0


class TestThemeSwitch:
    def test_theme_switch_before_first_open_shows_dark_icons(
        self, qtbot, qapp, light_theme
    ) -> None:
        toolbar = _toolbar(qtbot)
        apply_theme(qapp, ThemeMode.DARK)
        shapes = _open(qtbot, toolbar, "rectangle")
        for button in shapes._buttons:
            assert button.item.icon_name, button.item.name
            assert _image(button._thumb_label.pixmap()) == _tile_scaled(
                icons.get_pixmap(button.item.icon_name, THUMB_SIZE)), button.item.name
        trees = _open(qtbot, toolbar, "tree")
        for button in trees._buttons:
            assert _image(button._thumb_label.pixmap()) == _tile_scaled(
                _expected_sprite(button.item)), button.item.name

    def test_theme_switch_after_open_retints_icons_and_keeps_sprites(
        self, qtbot, qapp, light_theme
    ) -> None:
        toolbar = _toolbar(qtbot)
        shapes = _open(qtbot, toolbar, "rectangle")
        trees = _open(qtbot, toolbar, "tree")
        light_icons = [_image(b._thumb_label.pixmap()) for b in shapes._buttons]
        light_trees = [_image(b._thumb_label.pixmap()) for b in trees._buttons]

        apply_theme(qapp, ThemeMode.DARK)

        dark_icons = [_image(b._thumb_label.pixmap()) for b in shapes._buttons]
        assert all(a != b for a, b in zip(light_icons, dark_icons, strict=True))
        for button, image in zip(shapes._buttons, dark_icons, strict=True):
            assert image == _tile_scaled(icons.get_pixmap(button.item.icon_name, THUMB_SIZE))
        assert [_image(b._thumb_label.pixmap()) for b in trees._buttons] == light_trees

    def test_theme_switch_does_not_render_unopened_tiles(
        self, qtbot, qapp, light_theme, svg_renders
    ) -> None:
        toolbar = _toolbar(qtbot)
        apply_theme(qapp, ThemeMode.DARK)
        apply_theme(qapp, ThemeMode.LIGHT)
        assert svg_renders == []
        assert not any(b.thumbnail_loaded for d in toolbar._category_dropdowns
                       for b in d._buttons if not b.item.icon_name)
        assert toolbar is not None


class TestLanguageSwitch:
    def test_german_build_shows_the_same_pictures_under_german_names(
        self, qtbot, qapp, light_theme
    ) -> None:
        english_toolbar = _toolbar(qtbot)
        english = _open(qtbot, english_toolbar, "tree")
        english_names = [b.item.name for b in english._buttons]
        english_images = [_image(b._thumb_label.pixmap()) for b in english._buttons]
        english.close()
        assert load_translator(qapp, "de")
        try:
            german_toolbar = _toolbar(qtbot)
            german = _open(qtbot, german_toolbar, "tree")
            german_names = [b.item.name for b in german._buttons]
            assert "Apfelbaum" in german_names and "Apple Tree" in english_names
            assert [_image(b._thumb_label.pixmap()) for b in german._buttons] == english_images
        finally:
            load_translator(qapp, "en")

    def test_german_search_renders_its_result_thumbnails(
        self, qtbot, qapp, light_theme, svg_renders
    ) -> None:
        assert load_translator(qapp, "de")
        try:
            toolbar = _toolbar(qtbot)
            search = toolbar._search_field
            search.setFocus()
            search.setText("Apfelbaum")
            results = search._popup._list
            assert results.count() >= 1
            row = next(results.item(i) for i in range(results.count())
                       if results.item(i).text() == "Apfelbaum")
            item = row.data(Qt.ItemDataRole.UserRole)
            assert item.thumbnail_rendered
            assert not row.icon().isNull()
            assert _image(item.thumbnail) == _image(_expected_sprite(item))
            # Only the matches were rendered, not the whole gallery.
            assert 0 < len(svg_renders) < 20
        finally:
            load_translator(qapp, "en")


class TestHoverRendersBeforeTheClick:
    def test_hovering_a_category_button_renders_only_its_items(
        self, qtbot, qapp, light_theme
    ) -> None:
        from PyQt6.QtCore import QPointF
        from PyQt6.QtGui import QEnterEvent

        toolbar = _toolbar(qtbot)
        index, dropdown = _dropdown(toolbar, "tree")
        point = QPointF(5, 5)
        qapp.sendEvent(toolbar._category_buttons[index], QEnterEvent(point, point, point))

        trees = toolbar._categories[index].items
        assert all(item.thumbnail_rendered for item in trees)
        others = [item for i, c in enumerate(toolbar._categories) if i != index
                  for item in c.items]
        assert not all(item.thumbnail_rendered for item in others)
        # Rendering is not showing: the tiles still pull the pictures on first show.
        assert not any(b.thumbnail_loaded for b in dropdown._buttons)
        _open(qtbot, toolbar, "tree")
        for button in dropdown._buttons:
            assert _image(button._thumb_label.pixmap()) == _tile_scaled(
                _expected_sprite(button.item)), button.item.name
