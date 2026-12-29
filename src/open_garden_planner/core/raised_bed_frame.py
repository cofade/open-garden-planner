"""Raised-bed frame materials, separate from the bed's soil fill (#1322, #957).

A raised bed is a frame around soil. Before #1322 the 3D builder chose an
architectural frame material (corten, stone, concrete, terracotta, ...) from the
item's fill pattern, and painted the soil a uniform brown. Now the frame material
is its own property (``metadata["raised_bed_frame_material"]``; absent or
``None`` is the default wooden plank frame), while the item's fill colour,
pattern and pattern transform describe the soil in 3D. Legacy plans that
carried an architectural fill pattern are migrated by the loader
(``core.project``): the pattern becomes the frame material and the soil gets
``SOIL``.

Qt-free: stdlib and ``core.container_model`` only. The 3D builder
(``core.scene3d.builders.beds``) reads :func:`frame_material_spec`, and the
property table (``core.object_properties``) offers :data:`FRAME_MATERIALS`.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Final

from open_garden_planner.core.container_model import TERRACOTTA

#: ``metadata`` key holding a raised bed's frame material; absent/None is wood.
FRAME_MATERIAL_KEY: Final = "raised_bed_frame_material"

#: The architectural frame materials (FillPattern-like names), in panel order.
FRAME_MATERIALS: Final[tuple[str, ...]] = (
    "CORTEN", "STONE", "BRICK", "FLAGSTONE", "SLATE", "CONCRETE", "CLAY", "TERRACOTTA",
)

#: Material token -> (nominal frame thickness cm, surface name in SURFACES).
#: Note: container material constants (TERRACOTTA) are imported from container_model
#: rather than retyped as string literals (pinned by test_scene3d_builders_palette.py).
_FRAME_SPECS: Final[dict[str, tuple[float, str]]] = {
    "CORTEN": (1.5, "corten"),
    "STONE": (8.0, "masonry"),
    "BRICK": (8.0, "masonry"),
    "FLAGSTONE": (8.0, "masonry"),
    "SLATE": (8.0, "masonry"),
    "CONCRETE": (6.0, "concrete_wall"),
    "CLAY": (6.0, "concrete_wall"),
    "TERRACOTTA": (4.0, TERRACOTTA),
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
    return _FRAME_SPECS.get(material)
