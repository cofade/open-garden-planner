"""Gallery item/category data and thumbnail rendering helpers.

Single source of truth for gallery items, used by both the toolbar
category dropdowns and the global object search. Keeps the rendering
helpers and category-building logic out of any panel/widget class so
multiple call sites can share them.

Thumbnails of sprite art are rendered on first use, not when the categories
are built (#1057): building them eagerly was 76 % of one main-window build
(130 SVG renders per window). A ``GalleryItem`` built with a
``thumbnail_factory`` renders its picture the first time ``thumbnail`` is
read; the dropdown reads it when it is first shown, the global search when
an item first appears in its results.
"""

import logging
from collections.abc import Callable
from functools import partial
from pathlib import Path
from typing import Any

from PyQt6.QtCore import QCoreApplication, QRectF, Qt
from PyQt6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen, QPixmap
from PyQt6.QtSvg import QSvgRenderer

from open_garden_planner.core.fill_patterns import _TEXTURES_DIR, FillPattern
from open_garden_planner.core.furniture_renderer import (
    _FURNITURE_DIR,
    _FURNITURE_FILES,
    _INFRASTRUCTURE_DIR,
    _INFRASTRUCTURE_FILES,
)
from open_garden_planner.core.object_types import OBJECT_STYLES, ObjectType
from open_garden_planner.core.plant_art.resolve import (
    EXACT_CATEGORY_ALIASES,
    GROUP_CATEGORIES,
    resolve_sprite,
)
from open_garden_planner.core.plant_renderer import (
    _CATEGORIES_DIR,
    _CATEGORY_FILES,
    PlantCategory,
    _resolve_svg_path,
    _sprite_path,
)
from open_garden_planner.core.tools import ToolType
from open_garden_planner.ui.icons import get_pixmap
from open_garden_planner.ui.theme import theme_qcolor

THUMB_SIZE = 64


def gallery_matches(
    item: Any,
    text: str = "",
    *,
    layers: set[str] | None = None,
    functions: set[str] | None = None,
    plan_region: str | None = None,
    my_region_only: bool = False,
) -> bool:
    """Artwork categories never supply botanical traits; use catalog aliases.

    ``plan_region``/``my_region_only`` apply the one plant-region visibility rule
    (#1250, ADR-091); the filter is off by default.
    """
    from open_garden_planner.core.plant_regions import is_region_visible
    from open_garden_planner.services.bundled_species_db import lookup_species
    from open_garden_planner.services.permaculture import matches_traits

    if item.object_type not in (ObjectType.TREE, ObjectType.SHRUB, ObjectType.PERENNIAL):
        if not text and (layers or functions):
            return False
        return not text or text.casefold() in item.name.casefold()
    record = lookup_species(item.species) or lookup_species(item.name) or {}
    if not is_region_visible(record.get("regions"), plan_region, my_region_only):
        return False
    text_matches = not text or text.casefold() in item.name.casefold() or matches_traits(record, text)
    return text_matches and matches_traits(record, layers=layers, functions=functions)


ThumbnailFactory = Callable[[], QPixmap | None]


class GalleryItem:
    """A single placeable object in the gallery.

    ``thumbnail_factory`` defers the picture to first use (#1057): the first read
    of ``thumbnail`` calls it once and keeps the result. Only theme-neutral art
    may be deferred. A themed icon keeps its eager pixmap and its ``icon_name``,
    which ``refresh_icon_thumbnails`` re-renders on a theme switch.
    """

    def __init__(
        self,
        name: str,
        tool_type: ToolType,
        object_type: ObjectType | None = None,
        thumbnail: QPixmap | None = None,
        species: str = "",
        plant_category: PlantCategory | None = None,
        icon_name: str = "",
        thumbnail_factory: ThumbnailFactory | None = None,
        sprite_path: Path | None = None,
    ) -> None:
        self.name = name
        self.tool_type = tool_type
        self.object_type = object_type
        if thumbnail_factory is not None and icon_name:
            raise ValueError("a themed icon thumbnail cannot be deferred: "
                             "refresh_icon_thumbnails re-tints it eagerly")
        self._thumbnail = thumbnail
        self._thumbnail_factory = thumbnail_factory if thumbnail is None else None
        self.species = species
        # The bundled sprite file the gallery maps for this item, BEFORE any
        # fallback (a missing species file falls back to its category's sprite,
        # a missing furniture file to a coloured circle). ``bundled_sprite_problems``
        # checks these, so a missing asset cannot pass as a fallback picture.
        self.sprite_path = sprite_path
        self.plant_category = plant_category
        # Non-empty when the thumbnail came from a themed UI icon — marks the
        # item for re-rendering on theme switch (refresh_icon_thumbnails).
        self.icon_name = icon_name

    @property
    def thumbnail(self) -> QPixmap | None:
        """The picture, rendered on the first read when it was deferred."""
        factory = self._thumbnail_factory
        if factory is not None:
            # Called before it is cleared: a factory that raises raises again on
            # the next read instead of leaving a blank picture for good.
            self._thumbnail = factory()
            self._thumbnail_factory = None
        return self._thumbnail

    @thumbnail.setter
    def thumbnail(self, pixmap: QPixmap | None) -> None:
        self._thumbnail_factory = None
        self._thumbnail = pixmap

    @property
    def thumbnail_rendered(self) -> bool:
        """False while a deferred picture has not been rendered yet."""
        return self._thumbnail_factory is None


class GalleryCategory:
    """A named group of gallery items.

    `icon_name` is the basename of the SVG file in resources/icons/ui/
    used by the toolbar button. Stored alongside the (translated) name so
    that icon lookup is locale-independent.
    """

    def __init__(
        self,
        name: str,
        items: list[GalleryItem],
        icon_name: str = "",
    ) -> None:
        self.name = name
        self.items = items
        self.icon_name = icon_name


def _tr(text: str) -> str:
    return QCoreApplication.translate("GalleryData", text)


def _species_thumbnail(object_type: ObjectType, species: str) -> QPixmap | None:
    """The thumbnail of a gallery species: the sprite the canvas draws for it — its own,
    or its category's for a species that has none (Miscanthus, Windmill Palm: #940)."""
    path = _resolve_svg_path(object_type, species)
    return None if path is None else render_svg_thumbnail(path)


def _svg_or_circle(svg_path: Path, fallback: QColor) -> QPixmap:
    """A sprite thumbnail, or the coloured circle when the sprite is missing."""
    thumb = render_svg_thumbnail(svg_path)
    return render_color_circle_thumbnail(fallback) if thumb is None else thumb


def _category_svg(category: PlantCategory) -> Path:
    return _CATEGORIES_DIR / f"{_CATEGORY_FILES.get(category, '')}.svg"


def _category_thumbnail(category: PlantCategory) -> QPixmap | None:
    return render_svg_thumbnail(_category_svg(category))


def _intended_species_svg(object_type: ObjectType, species: str) -> Path | None:
    """The sprite file a species is MEANT to have, whether it exists or not:
    the resolution with every candidate assumed present (``available=None``)."""
    sprite = resolve_sprite(object_type.name, species)
    return None if sprite is None else _sprite_path(sprite)


#: Gallery species that are drawn with their category's sprite on purpose (#940).
#: Any other gallery species whose sprite is a category sprite is a defect.
#: Date Palm shares the palm category look (``core/plant_art.resolve``, #1223).
GALLERY_CATEGORY_FALLBACKS: frozenset[str] = frozenset(
    {"miscanthus", "windmill palm", "date palm"}
)


def _painted_thumbnail(obj_type: ObjectType) -> QPixmap | None:
    # Looked up at call time, like every factory's renderer, so a test can count it.
    return thumbnail_for(obj_type)


def render_svg_thumbnail(svg_path: Path, size: int = THUMB_SIZE) -> QPixmap | None:
    """Render an SVG file to a square pixmap, preserving its aspect ratio.

    Non-square art (bench 180x60, lounger 70x190, ...) is letterboxed inside
    the square instead of being stretched to fill it (#308) — the viewBox
    aspect is the object's real footprint, so the thumbnail must keep it.
    """
    if not svg_path.exists():
        return None
    renderer = QSvgRenderer(str(svg_path))
    if not renderer.isValid():
        return None
    image = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    view = renderer.viewBoxF()
    if view.width() > 0 and view.height() > 0 and abs(view.width() - view.height()) > 1e-6:
        scale = size / max(view.width(), view.height())
        w, h = view.width() * scale, view.height() * scale
        target = QRectF((size - w) / 2, (size - h) / 2, w, h)
    else:
        target = QRectF(0, 0, size, size)
    renderer.render(painter, target)
    painter.end()
    return QPixmap.fromImage(image)


def render_string_lights_thumbnail(size: int = THUMB_SIZE) -> QPixmap:
    from open_garden_planner.ui.canvas.items.string_lights_paint import (
        render_string_lights_thumbnail as _render,
    )

    return _render(size)


def thumbnail_for(obj_type: ObjectType) -> QPixmap | None:
    """The gallery's own painted picture for a type with no sprite (a string of
    lights, a pergola since #769), else None. The gallery and the Properties
    panel's Type dropdown share this one seam, so the two can never show
    different pictures (L5.4, #389)."""
    if obj_type == ObjectType.STRING_LIGHTS:
        return render_string_lights_thumbnail()
    if obj_type == ObjectType.PERGOLA:
        from open_garden_planner.ui.canvas.items.pergola_paint import (
            render_pergola_thumbnail as _render,
        )

        return _render()
    return None


def render_texture_thumbnail(
    pattern: FillPattern, color: QColor, size: int = THUMB_SIZE
) -> QPixmap | None:
    """Render a rounded textured thumbnail for surfaces."""
    from open_garden_planner.core.fill_patterns import _TEXTURE_FILES

    filename = _TEXTURE_FILES.get(pattern)
    if filename is None:
        return None
    texture_path = _TEXTURES_DIR / f"{filename}.png"
    if not texture_path.exists():
        return None
    tex_pixmap = QPixmap(str(texture_path))
    if tex_pixmap.isNull():
        return None

    image = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)

    clip_path = QPainterPath()
    clip_path.addRoundedRect(QRectF(2, 2, size - 4, size - 4), 6, 6)
    painter.setClipPath(clip_path)
    scaled = tex_pixmap.scaled(size, size, Qt.AspectRatioMode.KeepAspectRatioByExpanding)
    painter.drawPixmap(0, 0, scaled)
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceAtop)
    tint = QColor(color.red(), color.green(), color.blue(), 50)
    painter.fillRect(0, 0, size, size, tint)
    painter.end()
    return QPixmap.fromImage(image)


def render_tool_icon_thumbnail(icon_name: str, size: int = THUMB_SIZE) -> QPixmap | None:
    """Render a themed UI icon (resources/icons/ui/) as a thumbnail.

    Goes through the central provider (ui/icons.py) so the line icon is
    tinted from the active theme; returns None for unknown names so callers
    keep their existing fallbacks.
    """
    return get_pixmap(icon_name, size)


def render_color_circle_thumbnail(color: QColor, size: int = THUMB_SIZE) -> QPixmap:
    """Fallback colored circle when no SVG/texture is available."""
    image = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setBrush(color)
    pen_color = QColor(color.red() // 2, color.green() // 2, color.blue() // 2)
    painter.setPen(QPen(pen_color, 2))
    margin = 4
    painter.drawEllipse(margin, margin, size - 2 * margin, size - 2 * margin)
    painter.end()
    return QPixmap.fromImage(image)


def render_color_rect_thumbnail(color: QColor, size: int = THUMB_SIZE) -> QPixmap:
    """Fallback colored rounded-rect when no SVG/texture is available.

    The rectangular sibling of :func:`render_color_circle_thumbnail`, so a
    rectangle-shaped object (e.g. a trellis whose ``SOLID`` fill has no texture
    file) gets a rectangular icon instead of a misleading round one.
    """
    image = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setBrush(color)
    pen_color = QColor(color.red() // 2, color.green() // 2, color.blue() // 2)
    painter.setPen(QPen(pen_color, 2))
    margin = 6
    painter.drawRoundedRect(QRectF(margin, margin, size - 2 * margin, size - 2 * margin), 4, 4)
    painter.end()
    return QPixmap.fromImage(image)


def _shape_items() -> list[GalleryItem]:
    items: list[GalleryItem] = []
    for name, tool, obj, icon in [
        (_tr("Rectangle"), ToolType.RECTANGLE, ObjectType.GENERIC_RECTANGLE, "rectangle"),
        (_tr("Polygon"), ToolType.POLYGON, ObjectType.GENERIC_POLYGON, "polygon"),
        (_tr("Circle"), ToolType.CIRCLE, ObjectType.GENERIC_CIRCLE, "circle"),
        (_tr("Ellipse"), ToolType.ELLIPSE, ObjectType.GENERIC_ELLIPSE, "ellipse"),
        # Phase 13 Package B (US-B2): 3-point arc.
        (_tr("Arc (3-point)"), ToolType.ARC, ObjectType.GENERIC_CIRCLE, "arc"),
        # Phase 13 Package B (US-B1): cubic Bezier pen tool.
        (_tr("Bezier"), ToolType.BEZIER, ObjectType.GENERIC_POLYGON, "bezier"),
    ]:
        thumb = render_tool_icon_thumbnail(icon)
        icon_used = thumb is not None
        if thumb is None:
            thumb = render_color_circle_thumbnail(OBJECT_STYLES[obj].fill_color)
        items.append(GalleryItem(
            name=name, tool_type=tool, object_type=obj, thumbnail=thumb,
            icon_name=icon if icon_used else "",
        ))
    return items


def _tree_items() -> list[GalleryItem]:
    items: list[GalleryItem] = []
    for name, cat in [
        (_tr("Round Deciduous"), PlantCategory.ROUND_DECIDUOUS),
        (_tr("Columnar Tree"), PlantCategory.COLUMNAR_TREE),
        (_tr("Weeping Tree"), PlantCategory.WEEPING_TREE),
        (_tr("Conifer"), PlantCategory.CONIFER),
        (_tr("Fruit Tree"), PlantCategory.FRUIT_TREE),
        (_tr("Palm"), PlantCategory.PALM),
    ]:
        items.append(GalleryItem(
            name=name, tool_type=ToolType.TREE, object_type=ObjectType.TREE,
            thumbnail_factory=partial(_category_thumbnail, cat),
            sprite_path=_category_svg(cat),
            plant_category=cat,
        ))
    species = [
        ("Apple Tree", "apple_tree"), ("Cherry Tree", "cherry_tree"),
        ("Pear Tree", "pear_tree"), ("Plum Tree", "plum_tree"),
        ("Peach Tree", "peach_tree"), ("Fig Tree", "fig_tree"),
        ("Olive Tree", "olive_tree"), ("Lemon Tree", "lemon_tree"),
        ("Orange Tree", "orange_tree"), ("Walnut Tree", "walnut_tree"),
        ("Oak", "oak"), ("Maple", "maple"), ("Japanese Maple", "japanese_maple"),
        ("Birch", "birch"), ("Willow", "willow"), ("Magnolia", "magnolia"),
        ("Pine", "pine"), ("Spruce", "spruce"), ("Windmill Palm", "windmill_palm"),
        # #1223: the catalog's 30.5 m desert palm, reachable from the tree picker.
        ("Date Palm", "date_palm"),
    ]
    for species_name, svg_file in species:
        species_text = svg_file.replace("_", " ")
        items.append(GalleryItem(
            name=_tr(species_name), tool_type=ToolType.TREE, object_type=ObjectType.TREE,
            thumbnail_factory=partial(_species_thumbnail, ObjectType.TREE, species_text),
            sprite_path=_intended_species_svg(ObjectType.TREE, species_text),
            species=species_text,
        ))
    return items


def _shrub_items() -> list[GalleryItem]:
    items: list[GalleryItem] = []
    for name, cat in [
        (_tr("Spreading Shrub"), PlantCategory.SPREADING_SHRUB),
        (_tr("Compact Shrub"), PlantCategory.COMPACT_SHRUB),
    ]:
        items.append(GalleryItem(
            name=name, tool_type=ToolType.SHRUB, object_type=ObjectType.SHRUB,
            thumbnail_factory=partial(_category_thumbnail, cat),
            sprite_path=_category_svg(cat),
            plant_category=cat,
        ))
    species = [
        ("Boxwood", "boxwood"), ("Rhododendron", "rhododendron"),
        ("Blueberry", "blueberry"), ("Raspberry", "raspberry"),
        ("Blackberry", "blackberry"), ("Gooseberry", "gooseberry"),
        ("Currant", "currant"), ("Grape Vine", "grape_vine"), ("Holly", "holly"),
        ("Juniper", "juniper"), ("Forsythia", "forsythia"),
        ("Lilac", "lilac"), ("Elderberry", "elderberry"),
        ("Privet", "privet"), ("Viburnum", "viburnum"),
        ("Barberry", "barberry"), ("Camellia", "camellia"),
        ("Spirea", "spirea"), ("Bamboo", "bamboo"),
    ]
    for species_name, svg_file in species:
        species_text = svg_file.replace("_", " ")
        items.append(GalleryItem(
            name=_tr(species_name), tool_type=ToolType.SHRUB, object_type=ObjectType.SHRUB,
            thumbnail_factory=partial(_species_thumbnail, ObjectType.SHRUB, species_text),
            sprite_path=_intended_species_svg(ObjectType.SHRUB, species_text),
            species=species_text,
        ))
    hedge_style = OBJECT_STYLES[ObjectType.HEDGE_POLYGON]
    items.append(GalleryItem(
        name=_tr("Hedge"), tool_type=ToolType.HEDGE_POLYGON, object_type=ObjectType.HEDGE_POLYGON,
        thumbnail=render_texture_thumbnail(FillPattern.HEDGE, hedge_style.fill_color),
    ))
    return items


def _flower_items() -> list[GalleryItem]:
    items: list[GalleryItem] = []
    for name, cat in [
        (_tr("Flowering Perennial"), PlantCategory.FLOWERING_PERENNIAL),
        (_tr("Ornamental Grass"), PlantCategory.ORNAMENTAL_GRASS),
        (_tr("Ground Cover"), PlantCategory.GROUND_COVER),
        (_tr("Climbing Plant"), PlantCategory.CLIMBING_PLANT),
    ]:
        items.append(GalleryItem(
            name=name, tool_type=ToolType.PERENNIAL, object_type=ObjectType.PERENNIAL,
            thumbnail_factory=partial(_category_thumbnail, cat),
            sprite_path=_category_svg(cat),
            plant_category=cat,
        ))
    species = [
        ("Rose", "rose"), ("Lavender", "lavender"), ("Sunflower", "sunflower"),
        ("Tulip", "tulip"), ("Daffodil", "daffodil"), ("Dahlia", "dahlia"),
        ("Peony", "peony"), ("Iris", "iris"), ("Lily", "lily"),
        ("Marigold", "marigold"), ("Pot Marigold", "pot_marigold"),
        ("Zinnia", "zinnia"), ("Cosmos", "cosmos"),
        ("Aster", "aster"), ("Chrysanthemum", "chrysanthemum"),
        ("Geranium", "geranium"), ("Petunia", "petunia"), ("Pansy", "pansy"),
        ("Hydrangea", "hydrangea"), ("Clematis", "clematis"),
        ("Wisteria", "wisteria"), ("Jasmine", "jasmine"),
        ("Hibiscus", "hibiscus"), ("Crocus", "crocus"),
        ("Miscanthus", "miscanthus"),
        # #947: the curated water-plant species, placeable from the picker.
        ("Water Lily", "water_lily"), ("Broadleaf Cattail", "broadleaf_cattail"),
    ]
    for species_name, svg_file in species:
        species_text = svg_file.replace("_", " ")
        items.append(GalleryItem(
            name=_tr(species_name), tool_type=ToolType.PERENNIAL, object_type=ObjectType.PERENNIAL,
            thumbnail_factory=partial(_species_thumbnail, ObjectType.PERENNIAL, species_text),
            sprite_path=_intended_species_svg(ObjectType.PERENNIAL, species_text),
            species=species_text,
        ))
    return items


def _veggie_items() -> list[GalleryItem]:
    items: list[GalleryItem] = []
    for name, cat in [
        (_tr("Vegetable"), PlantCategory.VEGETABLE),
        (_tr("Herb"), PlantCategory.HERB),
    ]:
        items.append(GalleryItem(
            name=name, tool_type=ToolType.PERENNIAL, object_type=ObjectType.PERENNIAL,
            thumbnail_factory=partial(_category_thumbnail, cat),
            sprite_path=_category_svg(cat),
            plant_category=cat,
        ))
    species = [
        ("Tomato", "tomato"), ("Pepper", "pepper"), ("Eggplant", "eggplant"),
        ("Zucchini", "zucchini"), ("Cucumber", "cucumber"), ("Pumpkin", "pumpkin"),
        ("Bean", "bean"), ("Pea", "pea"), ("Corn", "corn"),
        ("Carrot", "carrot"), ("Radish", "radish"), ("Potato", "potato"),
        ("Onion", "onion"), ("Garlic", "garlic"), ("Lettuce", "lettuce"),
        ("Spinach", "spinach"), ("Cabbage", "cabbage"), ("Kale", "kale"),
        ("Broccoli", "broccoli"), ("Basil", "basil"), ("Rosemary", "rosemary"),
        ("Thyme", "thyme"), ("Sage", "sage"), ("Mint", "mint"),
        ("Parsley", "parsley"), ("Cilantro", "cilantro"), ("Dill", "dill"),
        ("Chives", "chives"), ("Oregano", "oregano"),
    ]
    for species_name, svg_file in species:
        species_text = svg_file.replace("_", " ")
        items.append(GalleryItem(
            name=_tr(species_name), tool_type=ToolType.PERENNIAL, object_type=ObjectType.PERENNIAL,
            thumbnail_factory=partial(_species_thumbnail, ObjectType.PERENNIAL, species_text),
            sprite_path=_intended_species_svg(ObjectType.PERENNIAL, species_text),
            species=species_text,
        ))
    return items


def _structure_items() -> list[GalleryItem]:
    items: list[GalleryItem] = []
    structures = [
        (_tr("House"), ToolType.HOUSE, ObjectType.HOUSE, "house", FillPattern.ROOF_TILES),
        (_tr("Garage/Shed"), ToolType.GARAGE_SHED, ObjectType.GARAGE_SHED, "shed", FillPattern.CONCRETE),
        (_tr("Greenhouse"), ToolType.GREENHOUSE, ObjectType.GREENHOUSE, "greenhouse", FillPattern.GLASS),
    ]
    for name, tool, obj, icon, pattern in structures:
        style = OBJECT_STYLES[obj]
        thumb = render_tool_icon_thumbnail(icon)
        icon_used = thumb is not None
        if thumb is None:
            thumb = render_texture_thumbnail(pattern, style.fill_color)
        items.append(GalleryItem(
            name=name, tool_type=tool, object_type=obj, thumbnail=thumb,
            icon_name=icon if icon_used else "",
        ))
    # A pergola is a parametric structure now (#769): its thumbnail is the same
    # picture its canvas item paints, from the one layout in ``core.pergola``.
    items.append(GalleryItem(
        name=_tr("Pergola"), tool_type=ToolType.PERGOLA, object_type=ObjectType.PERGOLA,
        thumbnail_factory=partial(_painted_thumbnail, ObjectType.PERGOLA),
    ))
    return items


def _furniture_items() -> list[GalleryItem]:
    items: list[GalleryItem] = []
    furniture = [
        (_tr("Table (Rect.)"), ToolType.TABLE_RECTANGULAR, ObjectType.TABLE_RECTANGULAR),
        (_tr("Table (Round)"), ToolType.TABLE_ROUND, ObjectType.TABLE_ROUND),
        (_tr("Chair"), ToolType.CHAIR, ObjectType.CHAIR),
        (_tr("Bench"), ToolType.BENCH, ObjectType.BENCH),
        (_tr("Parasol"), ToolType.PARASOL, ObjectType.PARASOL),
        (_tr("Lounger"), ToolType.LOUNGER, ObjectType.LOUNGER),
        (_tr("BBQ/Grill"), ToolType.BBQ_GRILL, ObjectType.BBQ_GRILL),
        (_tr("Fire Pit"), ToolType.FIRE_PIT, ObjectType.FIRE_PIT),
        # Package 3a roster (#308)
        (_tr("Picnic Table"), ToolType.PICNIC_TABLE, ObjectType.PICNIC_TABLE),
        (_tr("Hammock"), ToolType.HAMMOCK, ObjectType.HAMMOCK),
        (_tr("Swing"), ToolType.SWING, ObjectType.SWING),
        (_tr("Sandbox"), ToolType.SANDBOX, ObjectType.SANDBOX),
        (_tr("Trampoline"), ToolType.TRAMPOLINE, ObjectType.TRAMPOLINE),
        (_tr("Hot Tub"), ToolType.HOT_TUB, ObjectType.HOT_TUB),
        # Garden lights (Phase 17 L5.4, #389)
        (_tr("Garden Light"), ToolType.GARDEN_LIGHT, ObjectType.GARDEN_LIGHT),
        (_tr("String Lights"), ToolType.STRING_LIGHTS, ObjectType.STRING_LIGHTS),
    ]
    for name, tool, obj in furniture:
        items.append(GalleryItem(
            name=name, tool_type=tool, object_type=obj,
            thumbnail_factory=partial(_furniture_thumbnail, obj),
            sprite_path=(_FURNITURE_DIR / f"{_FURNITURE_FILES[obj]}.svg"
                         if obj in _FURNITURE_FILES else None),
        ))
    return items


def _furniture_thumbnail(obj: ObjectType) -> QPixmap:
    # A line (string lights) is painted by the canvas: it has no sprite.
    thumb = thumbnail_for(obj)
    if thumb is not None:
        return thumb
    svg_path = _FURNITURE_DIR / f"{_FURNITURE_FILES.get(obj, '')}.svg"
    return _svg_or_circle(svg_path, OBJECT_STYLES[obj].fill_color)


def _bed_and_surface_items() -> list[GalleryItem]:
    """Combined beds/surfaces: Paths&Surfaces plus the bed-shaped infrastructure items."""
    items: list[GalleryItem] = []
    surfaces = [
        (_tr("Garden Bed"), ToolType.GARDEN_BED, ObjectType.GARDEN_BED, "garden_bed", FillPattern.SOIL),
        (_tr("Lawn"), ToolType.LAWN, ObjectType.LAWN, "lawn", FillPattern.GRASS),
        (_tr("Mulch"), ToolType.MULCH, ObjectType.MULCH, "mulch", FillPattern.MULCH),
        (_tr("Terrace/Patio"), ToolType.TERRACE_PATIO, ObjectType.TERRACE_PATIO, "terrace", FillPattern.WOOD),
        (_tr("Driveway"), ToolType.DRIVEWAY, ObjectType.DRIVEWAY, "driveway", FillPattern.GRAVEL),
        (_tr("Pond/Pool"), ToolType.POND_POOL, ObjectType.POND_POOL, "pond", FillPattern.WATER),
    ]
    for name, tool, obj, icon, pattern in surfaces:
        style = OBJECT_STYLES[obj]
        thumb = render_texture_thumbnail(pattern, style.fill_color)
        icon_used = thumb is None
        if thumb is None:
            thumb = render_tool_icon_thumbnail(icon)
        items.append(GalleryItem(
            name=name, tool_type=tool, object_type=obj, thumbnail=thumb,
            icon_name=icon if icon_used and thumb is not None else "",
        ))
    bed_infra = [
        (_tr("Raised Bed"), ToolType.RAISED_BED, ObjectType.RAISED_BED),
        (_tr("Cold Frame"), ToolType.COLD_FRAME, ObjectType.COLD_FRAME),
    ]
    for name, tool, obj in bed_infra:
        svg_path = _INFRASTRUCTURE_DIR / f"{_INFRASTRUCTURE_FILES.get(obj, '')}.svg"
        items.append(GalleryItem(
            name=name, tool_type=tool, object_type=obj,
            thumbnail_factory=partial(_svg_or_circle, svg_path, OBJECT_STYLES[obj].fill_color),
            sprite_path=svg_path,
        ))
    return items


def _fence_items() -> list[GalleryItem]:
    items: list[GalleryItem] = []
    fences = [
        (_tr("Fence"), ToolType.FENCE, ObjectType.FENCE, "fence"),
        (_tr("Wall"), ToolType.WALL, ObjectType.WALL, "wall"),
        (_tr("Path"), ToolType.PATH, ObjectType.PATH, "path"),
    ]
    for name, tool, obj, icon in fences:
        thumb = render_tool_icon_thumbnail(icon)
        icon_used = thumb is not None
        if thumb is None:
            thumb = render_color_circle_thumbnail(OBJECT_STYLES[obj].stroke_color)
        items.append(GalleryItem(
            name=name, tool_type=tool, object_type=obj, thumbnail=thumb,
            icon_name=icon if icon_used else "",
        ))
    return items


def _infrastructure_items() -> list[GalleryItem]:
    """Garden infrastructure minus the bed-shaped items (which moved to Beds & Surfaces)."""
    items: list[GalleryItem] = []
    objects = [
        (_tr("Planter/Pot"), ToolType.PLANTER_POT, ObjectType.PLANTER_POT, _FURNITURE_DIR, _FURNITURE_FILES),
        (_tr("Compost Bin"), ToolType.COMPOST_BIN, ObjectType.COMPOST_BIN, _INFRASTRUCTURE_DIR, _INFRASTRUCTURE_FILES),
        (_tr("Rain Barrel"), ToolType.RAIN_BARREL, ObjectType.RAIN_BARREL, _INFRASTRUCTURE_DIR, _INFRASTRUCTURE_FILES),
        (_tr("Water Tap"), ToolType.WATER_TAP, ObjectType.WATER_TAP, _INFRASTRUCTURE_DIR, _INFRASTRUCTURE_FILES),
        (_tr("Tool Shed"), ToolType.TOOL_SHED, ObjectType.TOOL_SHED, _INFRASTRUCTURE_DIR, _INFRASTRUCTURE_FILES),
        # Package 3a roster (#308)
        (_tr("Wheelbarrow"), ToolType.WHEELBARROW, ObjectType.WHEELBARROW, _INFRASTRUCTURE_DIR, _INFRASTRUCTURE_FILES),
        (_tr("Bird Bath"), ToolType.BIRD_BATH, ObjectType.BIRD_BATH, _INFRASTRUCTURE_DIR, _INFRASTRUCTURE_FILES),
    ]
    for name, tool, obj, svg_dir, files_map in objects:
        svg_path = svg_dir / f"{files_map.get(obj, '')}.svg"
        items.append(GalleryItem(
            name=name, tool_type=tool, object_type=obj,
            thumbnail_factory=partial(_svg_or_circle, svg_path, OBJECT_STYLES[obj].fill_color),
            sprite_path=svg_path,
        ))
    return items


def _vertical_container_items() -> list[GalleryItem]:
    """Vertical & container gardening objects (US-C3).

    Containers/wall planters are soil-bearing plant-parents; the trellis is a
    vertical structure (plant-parent, no soil). All ride existing shape items.
    """
    items: list[GalleryItem] = []
    # ``shape`` drives the thumbnail so the icon matches the drawn object: the
    # round container gets a circular icon, the rectangle-based container / wall
    # planter / trellis get rectangular ones (the trellis' SOLID fill has no
    # texture, so it must not fall through to the round fallback — US-C3).
    container_specs = [
        (_tr("Container"), ToolType.CONTAINER_RECT, ObjectType.CONTAINER, "rect"),
        (_tr("Round Container"), ToolType.CONTAINER_ROUND, ObjectType.CONTAINER_ROUND, "circle"),
        (_tr("Wall Planter"), ToolType.WALL_PLANTER, ObjectType.WALL_PLANTER, "rect"),
        (_tr("Trellis"), ToolType.TRELLIS, ObjectType.TRELLIS, "rect"),
    ]
    for name, tool, obj, shape in container_specs:
        style = OBJECT_STYLES[obj]
        if shape == "circle":
            thumb = render_color_circle_thumbnail(style.fill_color)
        else:
            thumb = render_texture_thumbnail(style.fill_pattern, style.fill_color) or \
                render_color_rect_thumbnail(style.fill_color)
        items.append(GalleryItem(name=name, tool_type=tool, object_type=obj, thumbnail=thumb))
    return items


def build_toolbar_categories() -> list[GalleryCategory]:
    """Build the 11 toolbar categories that drive the category dropdowns.

    Order is by expected frequency of use. Each category maps 1:1 to a
    toolbar button and a Sims-style dropdown palette. The icon_name is the
    basename of an SVG in resources/icons/ui/.
    """
    return [
        GalleryCategory(_tr("Beds & Surfaces"), _bed_and_surface_items(), "garden_bed"),
        GalleryCategory(_tr("Basic Shapes"), _shape_items(), "rectangle"),
        GalleryCategory(_tr("Trees"), _tree_items(), "tree"),
        GalleryCategory(_tr("Shrubs & Hedges"), _shrub_items(), "shrub"),
        GalleryCategory(_tr("Flowers & Perennials"), _flower_items(), "flower"),
        GalleryCategory(_tr("Vegetables & Herbs"), _veggie_items(), "vegetable"),
        GalleryCategory(_tr("Structures"), _structure_items(), "house"),
        GalleryCategory(_tr("Furniture"), _furniture_items(), "furniture"),
        GalleryCategory(_tr("Fences & Walls"), _fence_items(), "fence"),
        GalleryCategory(_tr("Infrastructure"), _infrastructure_items(), "infrastructure"),
        GalleryCategory(
            _tr("Vertical & Container"), _vertical_container_items(), "vertical_container"
        ),
    ]


def refresh_icon_thumbnails(categories: list[GalleryCategory]) -> None:
    """Re-render icon-derived thumbnails after a theme switch (§8.21).

    Only items whose thumbnail came from a themed UI icon are touched;
    species/texture/furniture art is theme-neutral and keeps its pixmap.
    """
    for category in categories:
        for item in category.items:
            if item.icon_name:
                pixmap = get_pixmap(item.icon_name, THUMB_SIZE)
                if pixmap is not None:
                    item.thumbnail = pixmap


def bundled_sprite_problems(categories: list[GalleryCategory]) -> list[str]:
    """What is wrong with the sprite files the gallery maps; empty when nothing.

    The thumbnails themselves cannot tell: a missing species file falls back to
    its category's sprite and a missing furniture file to a coloured circle, and
    both are valid pictures. So this checks the mapped files directly: each one
    exists and is a valid SVG, a species drawn with a category sprite is in
    ``GALLERY_CATEGORY_FALLBACKS``, and every listed fallback is still one.
    ``--selftest`` runs it against the frozen bundle (#1057).
    """
    problems: list[str] = []
    fallbacks_seen: set[str] = set()
    for item in all_items(categories):
        path = item.sprite_path
        if path is None:
            continue
        if not path.is_file():
            problems.append(f"{item.name}: {path.name} is missing")
        elif not QSvgRenderer(str(path)).isValid():
            problems.append(f"{item.name}: {path.name} is not a valid SVG")
        if item.species and item.object_type is not None:
            sprite = resolve_sprite(item.object_type.name, item.species)
            if sprite is not None and sprite.group == GROUP_CATEGORIES:
                fallbacks_seen.add(item.species)
                if item.species not in GALLERY_CATEGORY_FALLBACKS:
                    problems.append(f"{item.name}: drawn with the {sprite.name} category "
                                    "sprite but not listed as a fallback")
    for species in sorted(GALLERY_CATEGORY_FALLBACKS - fallbacks_seen):
        if species not in EXACT_CATEGORY_ALIASES:
            problems.append(f"{species}: listed as a fallback but has no category alias")
        else:
            problems.append(f"{species}: listed as a fallback but not in the gallery")
    return problems


def safe_thumbnail(item: GalleryItem) -> QPixmap | None:
    """``item.thumbnail`` for a reader outside a tile (search row, drag).

    A factory that raises is logged and gives the "?" picture, never an error
    dialog. The tile has its own retry (``_ThumbnailButton._load_thumbnail``).
    """
    try:
        return item.thumbnail
    except Exception:
        logging.getLogger(__name__).exception("gallery thumbnail of %r failed", item.name)
        return question_mark_thumbnail()


def question_mark_thumbnail(size: int = THUMB_SIZE) -> QPixmap:
    """The "?" a tile shows for a picture it cannot have, as a pixmap (theme text colour)."""
    image = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    font = painter.font()
    font.setPixelSize(max(8, size * 5 // 16))
    painter.setFont(font)
    painter.setPen(theme_qcolor("text_secondary"))
    painter.drawText(QRectF(0, 0, size, size), Qt.AlignmentFlag.AlignCenter, "?")
    painter.end()
    return QPixmap.fromImage(image)


def all_items(categories: list[GalleryCategory]) -> list[GalleryItem]:
    """Flatten all items from all categories. Used for global search."""
    return [item for cat in categories for item in cat.items]
