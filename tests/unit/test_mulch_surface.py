"""Mulch as an object type: its style, its panel colours,
its place in each registry that lists the ground surfaces, and that it is a ground surface
(lies on the ground, no height) like a driveway."""

from __future__ import annotations

from PyQt6.QtGui import QColor

from open_garden_planner.core.agent.creates import _POLYGON_TYPE_NAMES, build_create_dict
from open_garden_planner.core.fill_patterns import MULCH_COLORS, FillPattern, mulch_color_key
from open_garden_planner.core.object_height import GROUND_SURFACE_TYPE_NAMES, lies_on_ground
from open_garden_planner.core.object_types import (
    OBJECT_STYLES,
    ObjectType,
    get_style,
    get_valid_types_for_shape,
)
from open_garden_planner.core.tools import ToolType
from open_garden_planner.ui.widgets.gallery_data import _bed_and_surface_items


def test_mulch_is_a_polygon_surface_with_the_mulch_texture() -> None:
    style = OBJECT_STYLES[ObjectType.MULCH]
    assert style.fill_pattern is FillPattern.MULCH
    assert style.display_name == "Mulch"
    assert ObjectType.MULCH in get_valid_types_for_shape("polygon")


def test_mulch_lies_on_the_ground_until_given_a_height() -> None:
    assert "MULCH" in GROUND_SURFACE_TYPE_NAMES
    assert lies_on_ground(ObjectType.MULCH, {})
    assert not lies_on_ground(ObjectType.MULCH, {"object_height_cm": 20.0})


def test_the_agent_can_create_mulch_as_a_polygon() -> None:
    assert "MULCH" in _POLYGON_TYPE_NAMES
    pts = [(100.0, 100.0), (400.0, 100.0), (400.0, 300.0)]
    built = build_create_dict(object_type="MULCH", points=pts,
                              canvas_width_cm=1000.0, canvas_height_cm=600.0)
    assert built["type"] == "polygon" and built["object_type"] == "MULCH"
    assert len(built["points"]) == 3


def test_mulch_has_a_tool_and_a_gallery_entry(qtbot: object) -> None:
    assert ToolType.MULCH.name == "MULCH"
    items = {item.object_type: item for item in _bed_and_surface_items()}
    assert items[ObjectType.MULCH].tool_type is ToolType.MULCH


def test_mulch_presets_are_distinct_and_recognised() -> None:
    keys = [key for key, _name, _hex in MULCH_COLORS]
    assert len(set(keys)) == len(keys) == 4
    for key, _name, hex_rgb in MULCH_COLORS:
        assert mulch_color_key(QColor(hex_rgb)) == key
    assert mulch_color_key(QColor("#33aa33")) is None
    # exact, alpha included: one channel step off a preset, or a see-through preset, is Custom
    assert mulch_color_key(QColor("#7b5234")) is None
    translucent = QColor("#7a5234")
    translucent.setAlpha(128)
    assert mulch_color_key(translucent) is None
    # the type's own default fill is a preset, so a fresh mulch reads "Bark", not "Custom"
    assert mulch_color_key(get_style(ObjectType.MULCH).fill_color) == "bark"
