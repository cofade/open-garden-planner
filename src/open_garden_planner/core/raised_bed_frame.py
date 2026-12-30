"""Raised-bed frame materials, separate from the bed's soil fill (#1322, #957).

A raised bed is a frame around soil. Before #1322 the 3D builder chose an
architectural frame material (corten, stone, concrete, terracotta, ...) from the
item's fill pattern, and painted the soil a uniform brown. Now the frame material
is its own property (``metadata["raised_bed_frame_material"]``; absent or
``None`` is the default wooden plank frame), while the item's fill colour,
pattern and pattern transform describe the soil in 3D. Legacy plans that
carried an architectural fill pattern are migrated by the loader
(``core.project``): the pattern becomes the frame material and the soil gets
``SOIL``; a legacy fill colour that was the frame's own colour is reset to the
default soil colour.

Qt-free: stdlib, ``core.container_model`` and the Qt-free palette (the baked
frame colours are resolved from ``core.scene3d.builders.palette`` at call time).
The 3D builder (``core.scene3d.builders.beds``) reads :func:`frame_material_spec`
and :func:`frame_material_color`, and the property table
(``core.object_properties``) offers :data:`FRAME_MATERIALS`.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, Final

from open_garden_planner.core.container_model import TERRACOTTA

if TYPE_CHECKING:
    from open_garden_planner.core.scene3d.builders.palette import PaletteColor

#: ``metadata`` key holding a raised bed's frame material; absent/None is wood.
FRAME_MATERIAL_KEY: Final = "raised_bed_frame_material"

#: The default raised-bed soil colour (``ObjectType.RAISED_BED``'s style fill).
#: A legacy bed whose fill colour was its architectural frame's colour migrates
#: to this soil colour (#1322 3D review).
DEFAULT_SOIL_RGB: Final = (139, 90, 43)
DEFAULT_SOIL_HEX: Final = "#8b5a2b"
#: RGB distance below which a legacy fill colour is the frame material's own,
#: not a chosen soil tone (the old Modern Garden's corten values are ~21-24
#: from the baked palette entry; a dark soil brown is more than 40 from slate).
FRAME_FILL_MATCH_RGB: Final = 32.0

#: The architectural frame materials (FillPattern-like names), in panel order.
FRAME_MATERIALS: Final[tuple[str, ...]] = (
    "CORTEN", "STONE", "BRICK", "FLAGSTONE", "SLATE", "CONCRETE", "CLAY", "TERRACOTTA",
)

#: Material token -> (nominal frame thickness cm, surface name in SURFACES,
#: baked colour entry in ``core.scene3d.builders.palette``). The palette entry is
#: resolved lazily: this Qt-free module is imported by the project loader and the
#: property table, while ``scene3d.builders`` imports this module through ``beds``.
#: Note: container material constants (TERRACOTTA) are imported from container_model
#: rather than retyped as string literals (pinned by test_scene3d_builders_palette.py).
_FRAME_SPECS: Final[dict[str, tuple[float, str, str]]] = {
    "CORTEN": (1.5, "corten", "CORTEN"),
    "STONE": (8.0, "masonry", "STONE"),
    "BRICK": (8.0, "masonry", "BRICK"),
    "FLAGSTONE": (8.0, "masonry", "FLAGSTONE"),
    "SLATE": (8.0, "masonry", "SLATE"),
    "CONCRETE": (6.0, "concrete_wall", "CONCRETE"),
    "CLAY": (6.0, "concrete_wall", "CLAY"),
    "TERRACOTTA": (4.0, TERRACOTTA, "TERRACOTTA"),
}


def is_frame_material(value: Any) -> bool:
    """Whether ``value`` names one of :data:`FRAME_MATERIALS` (a legacy fill pattern)."""
    return isinstance(value, str) and value in _FRAME_SPECS


def frame_material(metadata: Mapping[str, Any] | None) -> str | None:
    """The raised bed's frame material from ``metadata``.

    ``None`` for the default wooden planks — an absent, null or unknown value.
    """
    if not isinstance(metadata, Mapping):
        return None
    value = metadata.get(FRAME_MATERIAL_KEY)
    return value if is_frame_material(value) else None


def frame_material_spec(material: str | None) -> tuple[float, str] | None:
    """``(nominal thickness cm, surface)`` for a frame material, or ``None`` for wood."""
    if not isinstance(material, str):
        return None
    entry = _FRAME_SPECS.get(material)
    return None if entry is None else (entry[0], entry[1])


def frame_material_color(material: str | None) -> PaletteColor | None:
    """The baked 3D colour of a frame material, or ``None`` for wood/unknown."""
    if not isinstance(material, str):
        return None
    entry = _FRAME_SPECS.get(material)
    if entry is None:
        return None
    # Lazy import: ``beds.py`` imports this module and the palette imports every
    # builder through the ``scene3d.builders`` package.
    from open_garden_planner.core.scene3d.builders import palette

    color: PaletteColor = getattr(palette, entry[2])
    return color


def is_frame_material_fill_colour(material: str | None, rgb: tuple[int, int, int]) -> bool:
    """Whether ``rgb`` is close to the frame material's own baked colour.

    A legacy raised bed whose fill was coloured like its architectural frame
    (the modern garden's rust corten, a grey stone) gets the default soil colour
    when its pattern migrates; a colour already unlike the frame is kept as the
    user's soil tone.
    """
    color = frame_material_color(material)
    if color is None:
        return False
    return math.dist(rgb, color.srgb) <= FRAME_FILL_MATCH_RGB
