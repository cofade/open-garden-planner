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
    """Every sprite render and painted picture the gallery asks for."""
    calls: list[str] = []
    original = gallery_data.render_svg_thumbnail
    original_painted = gallery_data.thumbnail_for

    def counting(svg_path, size=THUMB_SIZE):
        calls.append(svg_path.name)
        return original(svg_path, size)

    def counting_painted(obj_type):
        calls.append(f"painted:{obj_type.name}")
        return original_painted(obj_type)

    monkeypatch.setattr(gallery_data, "render_svg_thumbnail", counting)
    monkeypatch.setattr(gallery_data, "thumbnail_for", counting_painted)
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
        toolbar = win.category_toolbar
        deferred = [i for i in all_items(toolbar._categories) if not i.thumbnail_rendered]
        # The sprite roster (categories, species, furniture, infrastructure, ...).
        assert len(deferred) >= 120

        # Showing the window, as start-up does, renders and loads nothing. The hover
        # filters are detached first: the offscreen cursor may rest on a button.
        for button in toolbar._category_buttons:
            toolbar._hover_categories.pop(button, None)
            button.removeEventFilter(toolbar)
        win.show()
        qtbot.waitExposed(win)
        qtbot.wait(50)
        assert svg_renders == []
        assert not any(i.thumbnail_rendered for i in deferred)
        assert not any(b.thumbnail_loaded for d in toolbar._category_dropdowns
                       for b in d._buttons)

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
                       for b in d._buttons)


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


class TestFallbackAndContract:
    def test_a_deferred_picture_that_is_missing_shows_the_question_mark(self, qtbot) -> None:
        from open_garden_planner.core.tools import ToolType
        from open_garden_planner.ui.widgets.category_dropdown import _ThumbnailButton

        item = GalleryItem("Nothing", ToolType.TREE, thumbnail_factory=lambda: None)
        button = _ThumbnailButton(item)
        qtbot.addWidget(button)
        assert button._thumb_label.text() == ""
        button.show()
        qtbot.waitExposed(button)
        assert button.thumbnail_loaded and item.thumbnail_rendered
        assert button._thumb_label.text() == "?"

    def test_a_factory_that_raises_raises_again_on_the_next_read(self) -> None:
        from open_garden_planner.core.tools import ToolType

        calls: list[int] = []

        def broken() -> QPixmap:
            calls.append(1)
            raise RuntimeError("bad sprite")

        item = GalleryItem("Broken", ToolType.TREE, thumbnail_factory=broken)
        for _ in range(2):
            with pytest.raises(RuntimeError):
                _ = item.thumbnail
        assert calls == [1, 1] and not item.thumbnail_rendered

    def test_a_tile_whose_factory_raises_shows_the_question_mark_and_retries(
        self, qtbot
    ) -> None:
        from open_garden_planner.core.tools import ToolType
        from open_garden_planner.ui.widgets.category_dropdown import _ThumbnailButton

        good = render_svg_thumbnail(_CATEGORIES_DIR / f"{_CATEGORY_FILES[next(iter(_CATEGORY_FILES))]}.svg")
        results: list[QPixmap | Exception] = [RuntimeError("bad sprite"), good]

        def flaky() -> QPixmap:
            result = results.pop(0)
            if isinstance(result, Exception):
                raise result
            return result

        item = GalleryItem("Flaky", ToolType.TREE, thumbnail_factory=flaky)
        button = _ThumbnailButton(item)
        qtbot.addWidget(button)
        button.show()
        qtbot.waitExposed(button)
        assert button._thumb_label.text() == "?" and not button.thumbnail_loaded
        button.hide()
        button.show()
        assert button.thumbnail_loaded
        assert _image(button._thumb_label.pixmap()) == _tile_scaled(good)

    def test_a_themed_icon_cannot_be_deferred(self) -> None:
        from open_garden_planner.core.tools import ToolType

        with pytest.raises(ValueError):
            GalleryItem("Fence", ToolType.FENCE, icon_name="fence",
                        thumbnail_factory=lambda: None)


class TestHoverPrefetchesBeforeTheClick:
    def test_hovering_a_button_prefetches_only_its_category_in_idle_time(
        self, qtbot, qapp, light_theme
    ) -> None:
        from PyQt6.QtCore import QPointF
        from PyQt6.QtGui import QEnterEvent

        toolbar = _toolbar(qtbot)
        index, dropdown = _dropdown(toolbar, "tree")
        trees = toolbar._categories[index].items
        others = [item for i, c in enumerate(toolbar._categories) if i != index
                  for item in c.items if not item.thumbnail_rendered]
        # The offscreen cursor may rest on another button; only the hovered one counts.
        for button in toolbar._category_buttons:
            if button is not toolbar._category_buttons[index]:
                toolbar._hover_categories.pop(button, None)
                button.removeEventFilter(toolbar)
        point = QPointF(5, 5)
        qapp.sendEvent(toolbar._category_buttons[index], QEnterEvent(point, point, point))

        # The hover itself renders nothing: the prefetch runs in later turns.
        assert not any(item.thumbnail_rendered for item in trees)
        qapp.processEvents()
        assert sum(item.thumbnail_rendered for item in trees) <= 2
        qtbot.waitUntil(lambda: all(item.thumbnail_rendered for item in trees))
        assert not any(item.thumbnail_rendered for item in others)
        # Rendering is not showing: the tiles still pull the pictures on first show.
        assert not any(b.thumbnail_loaded for b in dropdown._buttons)
        _open(qtbot, toolbar, "tree")
        for button in dropdown._buttons:
            assert _image(button._thumb_label.pixmap()) == _tile_scaled(
                _expected_sprite(button.item)), button.item.name

    def test_a_click_during_the_prefetch_renders_the_rest_on_show(
        self, qtbot, qapp, light_theme
    ) -> None:
        from PyQt6.QtCore import QPointF
        from PyQt6.QtGui import QEnterEvent

        toolbar = _toolbar(qtbot)
        index, dropdown = _dropdown(toolbar, "flower")
        point = QPointF(5, 5)
        qapp.sendEvent(toolbar._category_buttons[index], QEnterEvent(point, point, point))
        _open(qtbot, toolbar, "flower")
        for button in dropdown._buttons:
            assert button.thumbnail_loaded
            assert _image(button._thumb_label.pixmap()) == _tile_scaled(
                _expected_sprite(button.item)), button.item.name


def _hover(qapp, button) -> None:
    from PyQt6.QtCore import QPointF
    from PyQt6.QtGui import QEnterEvent

    point = QPointF(5, 5)
    qapp.sendEvent(button, QEnterEvent(point, point, point))


class TestOnePrefetchQueuePerWindow:
    def test_two_hovers_share_one_queue_last_hovered_first(
        self, qtbot, qapp, light_theme, svg_renders
    ) -> None:
        toolbar = _toolbar(qtbot)
        tree_index, _ = _dropdown(toolbar, "tree")
        flower_index, _ = _dropdown(toolbar, "flower")
        trees = toolbar._categories[tree_index].items
        flowers = toolbar._categories[flower_index].items
        for i, button in enumerate(toolbar._category_buttons):
            if i not in (tree_index, flower_index):
                toolbar._hover_categories.pop(button, None)
                button.removeEventFilter(toolbar)

        _hover(qapp, toolbar._category_buttons[tree_index])
        qapp.processEvents()
        _hover(qapp, toolbar._category_buttons[flower_index])
        # One queue: the flowers moved to its head, the trees not yet rendered follow.
        queue = toolbar._prefetch
        assert queue[:len(flowers)] == flowers
        assert {id(i) for i in queue[len(flowers):]} == {
            id(i) for i in trees if not i.thumbnail_rendered}
        # At most one render per event-loop turn for the whole window.
        for _ in range(5):
            before = len(svg_renders)
            qapp.processEvents()
            assert len(svg_renders) - before <= 1
        qtbot.waitUntil(lambda: not toolbar._prefetch_timer.isActive())
        assert all(i.thumbnail_rendered for i in trees + flowers)

    def test_hiding_the_toolbar_stops_the_prefetch(self, qtbot, qapp, light_theme) -> None:
        toolbar = _toolbar(qtbot)
        index, _ = _dropdown(toolbar, "vegetable")
        _hover(qapp, toolbar._category_buttons[index])
        assert toolbar._prefetch_timer.isActive() and toolbar._prefetch
        toolbar.hide()
        assert not toolbar._prefetch_timer.isActive() and toolbar._prefetch == []
        rendered = sum(i.thumbnail_rendered for i in toolbar._categories[index].items)
        qtbot.wait(50)
        assert sum(i.thumbnail_rendered for i in toolbar._categories[index].items) == rendered
        # Shown again, the next hover queues what is left.
        toolbar.show()
        _hover(qapp, toolbar._category_buttons[index])
        qtbot.waitUntil(lambda: all(
            i.thumbnail_rendered for i in toolbar._categories[index].items))

    def test_closing_the_main_window_stops_the_prefetch(self, qtbot, qapp) -> None:
        from open_garden_planner.app.application import GardenPlannerApp

        win = GardenPlannerApp()
        qtbot.addWidget(win)
        win.show()
        qtbot.waitExposed(win)
        toolbar = win.category_toolbar
        index, _ = _dropdown(toolbar, "flower")
        _hover(qapp, toolbar._category_buttons[index])
        assert toolbar._prefetch_timer.isActive()
        win.close()
        assert not toolbar._prefetch_timer.isActive()


class TestReadersOutsideTheTile:
    def _broken_item(self) -> GalleryItem:
        from open_garden_planner.core.tools import ToolType

        def broken() -> QPixmap:
            raise RuntimeError("bad sprite")

        return GalleryItem("Brokenroot", ToolType.TREE, species="brokenroot",
                           thumbnail_factory=broken)

    def test_search_row_of_a_raising_factory_shows_the_question_mark(
        self, qtbot, light_theme
    ) -> None:
        from open_garden_planner.ui.widgets.gallery_data import (
            GalleryCategory,
            question_mark_thumbnail,
        )
        from open_garden_planner.ui.widgets.global_search import GlobalSearchField

        item = self._broken_item()
        field = GlobalSearchField([GalleryCategory("Trees", [item])])
        qtbot.addWidget(field)
        field._popup.populate([item])
        row = field._popup._list.item(0)
        assert row is not None and not row.icon().isNull()
        assert _image(row.icon().pixmap(THUMB_SIZE, THUMB_SIZE)) == _image(question_mark_thumbnail())

    def test_drag_reader_of_a_raising_factory_gets_the_question_mark(self) -> None:
        from open_garden_planner.ui.widgets.gallery_data import (
            question_mark_thumbnail,
            safe_thumbnail,
        )

        assert _image(safe_thumbnail(self._broken_item())) == _image(question_mark_thumbnail())

    def test_drag_uses_the_safe_reader(self) -> None:
        import inspect

        from open_garden_planner.ui.widgets.category_dropdown import _ThumbnailButton

        source = inspect.getsource(_ThumbnailButton.mouseMoveEvent)
        assert "safe_thumbnail(self._item)" in source
        assert "self._item.thumbnail" not in source
