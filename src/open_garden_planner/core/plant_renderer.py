"""Plant SVG rendering system.

Loads illustrated top-down SVG plant shapes and renders them
as cached QPixmaps for display on the garden canvas. Supports
category-based shapes (15 categories) and species-specific
illustrations (8+ popular species).
"""

import functools
import hashlib
import math
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from enum import Enum, auto
from pathlib import Path

from PyQt6.QtCore import QRectF
from PyQt6.QtGui import QColor, QPainter, QPixmap
from PyQt6.QtSvg import QSvgRenderer

from .object_types import ObjectType
from .object_types import is_plant_type as _is_plant_type
from .plant_art.resolve import (
    CATEGORY_SPRITES,
    DEFAULT_CATEGORY,
    SPECIES_SPRITES,
    SpriteRef,
    resolve_sprite,
)
from .sprite_raster import PixmapLru, paint_sprite, rasterise

# Directory containing plant SVG files
_PLANTS_DIR = Path(__file__).parent.parent / "resources" / "plants"
_CATEGORIES_DIR = _PLANTS_DIR / "categories"
_SPECIES_DIR = _PLANTS_DIR / "species"

# render_plant_pixmap allocates a size x size QImage straight from the
# requested diameter with no upper bound (#299 review). A large enough value
# fails allocation and yields a NULL (not None) QPixmap the paint path
# forwards to drawPixmap unchecked; measured elsewhere in this codebase
# (agent_api/creates.py) at ~0.26 GB / 0.5s for 8000 and ~2.3 GB / 3.0s for
# 24000. Mirrors that same _MAX_PLANT_DIAMETER_CM value here at the actual
# allocation site, so every caller is protected -- not just the one that
# happened to add its own validation first.
_MAX_RENDER_DIAMETER_PX = 5000


class PlantCategory(Enum):
    """Categories of plant shapes for SVG mapping."""

    ROUND_DECIDUOUS = auto()
    COLUMNAR_TREE = auto()
    WEEPING_TREE = auto()
    CONIFER = auto()
    SPREADING_SHRUB = auto()
    COMPACT_SHRUB = auto()
    ORNAMENTAL_GRASS = auto()
    FLOWERING_PERENNIAL = auto()
    GROUND_COVER = auto()
    CLIMBING_PLANT = auto()
    HEDGE_SECTION = auto()
    VEGETABLE = auto()
    HERB = auto()
    FRUIT_TREE = auto()
    PALM = auto()


# The three maps below are DERIVED from the Qt-free ``core/plant_art`` package
# (Phase 17 L1.7, #385): the 3D plant builder resolves a plant's recipe through
# the same tables and the same rule, so it cannot disagree with the sprite drawn
# here. A name that does not match raises KeyError at import — loudly.

# Map PlantCategory to SVG filename (without extension)
_CATEGORY_FILES: dict[PlantCategory, str] = {
    PlantCategory[name]: stem for name, stem in CATEGORY_SPRITES.items()
}

# Map species names (lowercase) to SVG filename (without extension) — the
# package's own dict, not a copy
_SPECIES_FILES: dict[str, str] = SPECIES_SPRITES

# Default category mapping for ObjectType
_OBJECT_TYPE_DEFAULT_CATEGORY: dict[ObjectType, PlantCategory] = {
    ObjectType[kind]: PlantCategory[name] for kind, name in DEFAULT_CATEGORY.items()
}

# Cache for QSvgRenderer instances (path -> renderer)
_renderer_cache: dict[str, QSvgRenderer] = {}

# Maximum pixmap cache entries and bytes before the least recently used goes.
# These are the pixmaps ``render_plant_pixmap`` hands out at a caller's own
# pixel size (list icons, thumbnails); what the canvas paints is cached by
# ``core.sprite_raster.SPRITE_CACHE`` (#785).
_PIXMAP_CACHE_MAX = 500
_PIXMAP_CACHE_MAX_BYTES = 32 * 1024 * 1024

# Cache for rendered pixmaps (cache_key -> QPixmap), least recently used first
_pixmap_cache = PixmapLru(_PIXMAP_CACHE_MAX_BYTES, _PIXMAP_CACHE_MAX)


def _get_renderer(svg_path: Path) -> QSvgRenderer | None:
    """Load or retrieve cached QSvgRenderer for an SVG file.

    Args:
        svg_path: Path to the SVG file

    Returns:
        QSvgRenderer instance, or None if file not found/invalid
    """
    key = str(svg_path)
    if key in _renderer_cache:
        return _renderer_cache[key]

    if not svg_path.exists():
        return None

    renderer = QSvgRenderer(str(svg_path))
    if not renderer.isValid():
        return None

    _renderer_cache[key] = renderer
    return renderer


@functools.lru_cache(maxsize=256)
def _resolve_svg_path(
    object_type: ObjectType,
    species: str = "",
    category: PlantCategory | None = None,
) -> Path | None:
    """Resolve the SVG file path for a plant.

    Priority:
    1. Species-specific SVG (if species name matches)
    2. Category SVG (if category specified)
    3. Default category based on ObjectType

    The rule itself is ``core.plant_art.resolve.resolve_sprite`` — the one
    resolution the 3D plant builder asks too (Phase 17 L1.7); this function
    only says which sprites exist as files and turns the answer into a path.
    A mapped sprite whose file is missing is skipped, as it always was.

    Args:
        object_type: The plant's ObjectType (TREE, SHRUB, PERENNIAL)
        species: Species name (optional)
        category: Plant category (optional)

    Returns:
        Path to SVG file, or None if not a plant type
    """
    if object_type not in _OBJECT_TYPE_DEFAULT_CATEGORY:
        return None
    sprite = resolve_sprite(
        object_type.name,
        species,
        category.name if category is not None else None,
        available=lambda candidate: _sprite_path(candidate).exists(),
    )
    return None if sprite is None else _sprite_path(sprite)


def _sprite_path(sprite: SpriteRef) -> Path:
    """The SVG file of a sprite (its group is the sub-directory's name)."""
    return _PLANTS_DIR / sprite.group / f"{sprite.name}.svg"


def _stable_random_for_item(item_id: str, seed_offset: int = 0) -> float:
    """Generate a stable pseudo-random value from an item ID.

    This ensures the same item always gets the same random variation,
    so plants don't change appearance on re-render.

    Args:
        item_id: Unique item identifier string
        seed_offset: Offset to generate different random values for the same item

    Returns:
        Float between 0.0 and 1.0
    """
    h = hashlib.md5(f"{item_id}:{seed_offset}".encode(), usedforsecurity=False).hexdigest()
    return int(h[:8], 16) / 0xFFFFFFFF


def _plant_rotation(item_id: str) -> float:
    """The stable turn (degrees) one plant's sprite is drawn with."""
    if not item_id:
        return 0.0
    return _stable_random_for_item(item_id, seed_offset=0) * 360.0


@dataclass(frozen=True, slots=True)
class SpriteSeason:
    """Discrete layers, so a year of scrubbing shares a handful of rasters."""

    foliage: bool
    sparse: bool
    autumn: bool
    bloom: bool
    fruit: bool
    dormant: bool
    blossom: str


def sprite_season(
    object_type: ObjectType, species: str, category: PlantCategory | None,
    metadata: Mapping[str, object], day: date, location: object,
) -> SpriteSeason | None:
    """Resolve the same plant and calendar as the forge without building a 3D scene."""
    from .phenology import (
        RIPENESS_PROGRESS_FROM,
        evaluate_sprite_phenology,
        plan_latitude,
        season_params,
    )
    from .plant_art import recipe_for, traits_for
    from .plant_art.traits3d import traits_with_override_json
    from .scene3d.record import PARAM_TRAITS3D_OVERRIDE

    path = _resolve_svg_path(object_type, species, category)
    if path is None:
        return None
    sprite = SpriteRef(path.parent.name, path.stem)
    params = season_params(metadata)
    frost = location.get("frost_dates") if isinstance(location, Mapping) else None
    state = evaluate_sprite_phenology(
        sprite, params, day, latitude_deg=plan_latitude(location),
        frost_dates=frost if isinstance(frost, Mapping) else None,
    )
    base = traits_for(sprite)
    traits = traits_with_override_json(base, params.get(PARAM_TRAITS3D_OVERRIDE))
    recipe = recipe_for(sprite)
    # A calendar can also describe a harvest of leaves, or a bloom window
    # without any modelled flowers. Only switch layers the forge builds.
    bloom = state.bloom > 0 and (
        traits.flower is not None or "clusters" in recipe or "puffs" in recipe or "umbels" in recipe
    )
    fruit = state.ripeness > RIPENESS_PROGRESS_FROM and (
        "fruit" in recipe or "fruit2" in recipe or "pods" in recipe
    )
    sparse = traits.deciduous and 0 < state.leaf_density < 0.5
    # Native flowers retain their illustrated colours. A fruit tree with a
    # custom 3D hue outside the four shared layers keeps its own species hue.
    blossom = traits.blossom_spec
    if blossom not in ("pink", "white", "yellow", "cream"):
        blossom = base.blossom_spec
    return SpriteSeason(
        foliage=state.leaf_density > 0,
        sparse=sparse,
        autumn=sparse and state.autumn_color > 0,
        bloom=bloom,
        fruit=fruit,
        dormant=state.leaf_density == 0 and bool(traits.leaf_months),
        blossom=blossom if bloom and blossom else "",
    )


def _draw_layer(painter: QPainter, rect: QRectF, renderer: QSvgRenderer, layer: str) -> None:
    # QtSvg fits an element to its own bounds. Map them through the whole
    # illustration's viewBox or a single fruit would fill the crown.
    box = renderer.viewBoxF()
    bounds = renderer.boundsOnElement(layer)
    if box.isEmpty() or bounds.isEmpty():
        return
    sx, sy = rect.width() / box.width(), rect.height() / box.height()
    target = QRectF(rect.x() + (bounds.x() - box.x()) * sx,
                    rect.y() + (bounds.y() - box.y()) * sy,
                    bounds.width() * sx, bounds.height() * sy)
    renderer.render(painter, layer, target)


def _draw_plant(
    painter: QPainter, rect: QRectF, renderer: QSvgRenderer, rotation: float,
    season: SpriteSeason | None = None,
) -> None:
    """THE way a plant sprite is drawn: turned about the middle of ``rect``."""
    painter.save()
    if abs(rotation) > 0.5:
        center = rect.center()
        painter.translate(center)
        painter.rotate(rotation)
        painter.translate(-center)
    if season is None:
        renderer.render(painter, rect)
    else:
        if season.foliage and not season.sparse:
            if renderer.elementExists("foliage"):
                _draw_layer(painter, rect, renderer, "foliage")
            else:
                renderer.render(painter, rect)
        else:
            parts = _get_renderer(_PLANTS_DIR / "seasonal.svg")
            if parts is not None:
                _draw_layer(painter, rect, parts, "dormant" if season.dormant else "wood")
                if season.sparse:
                    _draw_layer(painter, rect, parts, "autumn" if season.autumn else "sparse")
        if season.fruit and renderer.elementExists("fruit"):
            _draw_layer(painter, rect, renderer, "fruit")
        if season.bloom:
            if renderer.elementExists("bloom"):
                _draw_layer(painter, rect, renderer, "bloom")
            elif season.blossom:
                parts = _get_renderer(_PLANTS_DIR / "seasonal.svg")
                if parts is not None and parts.elementExists(season.blossom):
                    _draw_layer(painter, rect, parts, season.blossom)
    painter.restore()


def paint_plant(
    painter: QPainter,
    rect: QRectF,
    object_type: ObjectType,
    item_id: str = "",
    species: str = "",
    category: PlantCategory | None = None,
    tint_color: QColor | None = None,
    season: SpriteSeason | None = None,
) -> bool:
    """Paint a plant's sprite into ``rect`` (item units) as fine as ``painter``
    shows it — the canvas's way to draw a plant (#785).

    The resolution is ``core.sprite_raster.paint_sprite``'s, i.e. the one rule
    of ``core.raster_resolution``: this function never sees a pixel size.

    Returns:
        False if the type has no sprite (the caller paints its plain shape).
    """
    svg_path = _resolve_svg_path(object_type, species, category)
    if svg_path is None:
        return False
    renderer = _get_renderer(svg_path)
    if renderer is None:
        return False
    rotation = _plant_rotation(item_id)
    return paint_sprite(
        painter,
        rect,
        ("plant", str(svg_path), season),
        lambda p, r: _draw_plant(p, r, renderer, 0.0, season),
        tint=tint_color,
        # The turn is applied when the cached bitmap is laid down (#845), so a
        # species' picture is shared by every instance whatever its angle. The
        # oversized path does not cache, so it bakes the turn in there.
        rotate_degrees=rotation,
        oversized_draw=lambda p, r: _draw_plant(p, r, renderer, rotation, season),
    )


def render_plant_pixmap(
    object_type: ObjectType,
    diameter: float,
    item_id: str = "",
    species: str = "",
    category: PlantCategory | None = None,
    tint_color: QColor | None = None,
) -> QPixmap | None:
    """Render a plant SVG to a QPixmap at the specified size.

    Uses caching for performance. Applies slight random rotation
    based on item_id for natural variation.

    Args:
        object_type: The plant's ObjectType
        diameter: Target diameter in pixels
        item_id: Unique item ID for stable randomization
        species: Species name for SVG lookup
        category: Plant category for SVG lookup
        tint_color: Optional color tint to apply

    Returns:
        QPixmap with rendered plant, or None if no SVG available
    """
    svg_path = _resolve_svg_path(object_type, species, category)
    if svg_path is None:
        return None

    renderer = _get_renderer(svg_path)
    if renderer is None:
        return None

    # Calculate render size (use integer pixels), capped against runaway
    # allocation from unbounded input (see _MAX_RENDER_DIAMETER_PX above).
    # Clamp BEFORE int() -- a non-finite diameter (e.g. Infinity, which
    # json.load accepts by default and could reach here from a hand-edited
    # .ogp) raises OverflowError converting straight to int, bypassing the
    # cap entirely (issue #299 review).
    if not math.isfinite(diameter):
        diameter = _MAX_RENDER_DIAMETER_PX
    size = max(int(min(diameter, _MAX_RENDER_DIAMETER_PX)), 4)

    # Generate stable random rotation for this specific item
    rotation = _plant_rotation(item_id)

    # Build cache key
    tint_key = tint_color.rgba() if tint_color else 0
    cache_key = f"{svg_path}:{size}:{int(rotation)}:{tint_key}"

    cached = _pixmap_cache.get(cache_key)
    if cached is not None:
        return cached

    # Render the SVG (turned, then tinted) to a pixmap of that size
    pixmap = rasterise(
        size, size, lambda p, r: _draw_plant(p, r, renderer, rotation), tint_color
    )
    if pixmap is None:
        return None
    _pixmap_cache.put(cache_key, pixmap)
    return pixmap


def is_plant_type(object_type: ObjectType | None) -> bool:
    """Check if an ObjectType is a plant type.

    Args:
        object_type: The object type to check

    Returns:
        True if this is a plant type (TREE, SHRUB, PERENNIAL)
    """
    return _is_plant_type(object_type)


def get_default_category(object_type: ObjectType) -> PlantCategory | None:
    """Get the default plant category for an ObjectType.

    Args:
        object_type: The object type

    Returns:
        Default PlantCategory, or None if not a plant type
    """
    return _OBJECT_TYPE_DEFAULT_CATEGORY.get(object_type)


def get_all_categories() -> list[PlantCategory]:
    """Get all available plant categories.

    Returns:
        List of all PlantCategory values
    """
    return list(PlantCategory)


def get_species_names() -> list[str]:
    """Get all recognized species names with unique SVGs.

    Returns:
        Sorted list of species names
    """
    return sorted(set(_SPECIES_FILES.keys()))


def clear_plant_cache() -> None:
    """Clear all cached renderers and pixmaps."""
    _renderer_cache.clear()
    _pixmap_cache.clear()
