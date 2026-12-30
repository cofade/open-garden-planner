"""#816 - the Qt-free object property table (``core/object_properties.py``).

Pins: the plain-data copies of Qt-side enums and limits equal their sources; the
module imports no Qt; every undo label is a literal the translation scanner reads;
every limit is enforced; every "shown for" rule holds for one object that has the
property and fails for one that does not.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from open_garden_planner.core import object_properties as op
from open_garden_planner.core.object_properties import (
    BY_KEY,
    PROPERTIES,
    ItemFacts,
    PropertyRefused,
    properties_for,
    spec_for,
    validate_request,
)

MODULE = Path(op.__file__)


# ── Pins to the Qt-side sources ───────────────────────────────────────────


def test_the_enum_names_are_the_enums() -> None:
    from open_garden_planner.core.fill_patterns import FillPattern
    from open_garden_planner.core.object_types import (
        PATH_FENCE_STYLES,
        PathFenceStyle,
        StrokeStyle,
    )

    assert tuple(p.name for p in FillPattern) == op.FILL_PATTERNS
    assert tuple(s.name for s in StrokeStyle) == op.STROKE_STYLES
    offered = [PathFenceStyle.NONE.name] + [
        style.name for category in ("path", "fence")
        for style, info in PATH_FENCE_STYLES.items() if info.category == category
    ]
    assert list(op.PATH_FENCE_STYLES) == offered, "the panel's Style combo, in its order"
    assert all(name in PathFenceStyle.__members__ for name in op.TEXTURED_PATH_STYLES)


def test_the_limits_are_item_looks() -> None:
    from open_garden_planner.core import item_look

    assert op.MIN_STROKE_WIDTH == item_look.MIN_STROKE_WIDTH
    assert op.MAX_STROKE_WIDTH == item_look.MAX_STROKE_WIDTH
    assert op.MAX_LINE_WIDTH_CM == item_look.MAX_LINE_WIDTH_CM
    assert op.MAX_FENCE_WIDTH_CM == item_look.MAX_FENCE_WIDTH_CM


def test_the_font_height_limits_are_the_panels(qtbot) -> None:
    from open_garden_planner.ui.canvas.items.text_item import TextItem
    from open_garden_planner.ui.panels import properties_panel

    assert TextItem.em_height_for_font_size(TextItem.MIN_FONT_SIZE) == op.MIN_FONT_HEIGHT_CM
    assert TextItem.em_height_for_font_size(
        properties_panel._TEXT_MAX_FONT_SIZE
    ) == op.MAX_FONT_HEIGHT_CM


def test_the_module_imports_no_qt_ui_app_or_agent_api() -> None:
    tree = ast.parse(MODULE.read_text(encoding="utf-8"))
    names = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names += [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.append(node.module)
    forbidden = ("PyQt6", "open_garden_planner.ui", "open_garden_planner.app",
                 "open_garden_planner.agent_api")
    assert not [n for n in names if n.startswith(forbidden)], names


def test_a_property_refusal_is_an_operation_refusal() -> None:
    """One refusal type across operations (#813): a caller that handles
    ``OperationRefused`` (the agent dispatcher, a GUI slot) handles a property refusal
    too, with its code and its English message; it is still a ``ValueError``."""
    from open_garden_planner.core.operations import OperationRefused

    refused = PropertyRefused("unchanged", "Nothing to change.")
    assert isinstance(refused, OperationRefused) and isinstance(refused, ValueError)
    assert (refused.code, refused.message, str(refused)) == (
        "unchanged", "Nothing to change.", "Nothing to change."
    )
    with pytest.raises(OperationRefused, match="Nothing to change"):
        raise refused


def test_every_undo_label_is_the_second_positional_literal() -> None:
    """``scripts/i18n_bindings.json`` reads ``call:PropertySpec:1``."""
    tree = ast.parse(MODULE.read_text(encoding="utf-8"))
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call)
             and isinstance(n.func, ast.Name) and n.func.id == "PropertySpec"]
    assert len(calls) == len(PROPERTIES)
    for call in calls:
        assert len(call.args) >= 2
        assert isinstance(call.args[1], ast.Constant) and isinstance(call.args[1].value, str)


def test_the_keys_are_unique_and_the_labels_are_the_panels() -> None:
    assert len(BY_KEY) == len(PROPERTIES)
    labels = {spec.key: spec.undo_label for spec in PROPERTIES}
    # the undo entries the panel has always written ("Change <label>")
    assert labels["name"] == "name"
    assert labels["label_visible"] == "label visibility"
    assert labels["path_fence_style"] == "path/fence style"
    assert labels["frost_protection_needed"] == "frost protection"
    assert {labels[k] for k in op.group_keys("fill_transform")} == {"fill pattern transform"}
    assert labels["area_label_visible"] == "area label visibility"


# ── Validation ────────────────────────────────────────────────────────────

RECT = ItemFacts(kind="rectangle", object_type="GENERIC_RECTANGLE", has_name=True,
                 has_label_visible=True, has_metadata=True, has_fill_transform=True,
                 shows_height_field=True)


def _facts_for(key: str) -> ItemFacts:
    """An object that has ``key``."""
    return POSITIVE[key]


@pytest.mark.parametrize("spec", [s for s in PROPERTIES if s.value_type in ("number", "integer")],
                         ids=lambda s: s.key)
def test_every_numeric_limit_is_enforced(spec: op.PropertySpec) -> None:
    facts = _facts_for(spec.key)
    low, high = spec.range_for(facts)
    assert low is not None and high is not None
    if not spec.exclusive_minimum and not (spec.zero_is_null and low == 0):
        assert spec.validate(facts, low) == low
    assert spec.validate(facts, high) == high
    with pytest.raises(PropertyRefused) as below:
        spec.validate(facts, low - 1)
    assert below.value.code == "out_of_range"
    with pytest.raises(PropertyRefused) as above:
        spec.validate(facts, high + 1)
    assert above.value.code == "out_of_range"
    with pytest.raises(PropertyRefused) as boolean:
        spec.validate(facts, True)
    assert boolean.value.code == "invalid_value", "a bool is not a number"
    with pytest.raises(PropertyRefused):
        spec.validate(facts, "12")
    with pytest.raises(PropertyRefused):
        spec.validate(facts, float("nan"))


#: The panel's spin-box ranges (``PropertiesPanel``), as the issue's table states them.
EXPECTED_RANGES: dict[str, tuple[float, float]] = {
    "fill_pattern_angle_deg": (-360.0, 360.0), "fill_pattern_scale": (0.1, 20.0),
    "fill_pattern_offset_x_cm": (-10000.0, 10000.0),
    "fill_pattern_offset_y_cm": (-10000.0, 10000.0),
    "stroke_width": (0.5, 20.0), "grid_spacing_cm": (1.0, 200.0), "soil_depth_cm": (1.0, 200.0),
    "container_height_cm": (1.0, 300.0), "container_soil_volume_l": (0.0, 100000.0),
    "object_height_cm": (0.0, 5000.0), "roof_pitch_deg": (5.0, 60.0),
    "roof_overhang_cm": (0.0, 150.0), "spacing_radius_cm": (0.0, 10000.0),
    "font_size_cm": (4.0, 3780.0),
}


def test_the_ranges_are_the_panels() -> None:
    numeric = {s.key for s in PROPERTIES if s.value_type in ("number", "integer")}
    assert numeric == set(EXPECTED_RANGES)
    for key, expected in EXPECTED_RANGES.items():
        assert BY_KEY[key].range_for(RECT) == expected, key


def test_the_stroke_width_limit_depends_on_the_object() -> None:
    spec = BY_KEY["stroke_width"]
    path = ItemFacts(kind="polyline", object_type="PATH")
    fence = ItemFacts(kind="polyline", object_type="FENCE")
    assert spec.range_for(RECT) == (0.5, 20.0)
    assert spec.range_for(path) == (0.5, 500.0)
    assert spec.range_for(fence) == (0.5, 100.0)
    assert spec.validate(path, 300) == 300.0
    with pytest.raises(PropertyRefused):
        spec.validate(fence, 300)


def test_zero_means_automatic_where_the_panel_says_so() -> None:
    plant = POSITIVE["spacing_radius_cm"]
    assert BY_KEY["spacing_radius_cm"].validate(plant, 0) is None
    assert BY_KEY["spacing_radius_cm"].validate(plant, None) is None
    assert BY_KEY["object_height_cm"].validate(RECT, 0.0) is None
    house = POSITIVE["roof_overhang_cm"]
    assert BY_KEY["roof_overhang_cm"].validate(house, 0) == 0.0, "0 is a real overhang"
    assert BY_KEY["roof_overhang_cm"].validate(house, None) is None


def test_null_is_refused_where_the_value_cannot_be_automatic() -> None:
    with pytest.raises(PropertyRefused) as refused:
        BY_KEY["stroke_width"].validate(RECT, None)
    assert refused.value.code == "invalid_value"
    with pytest.raises(PropertyRefused):
        BY_KEY["grid_spacing_cm"].validate(POSITIVE["grid_spacing_cm"], 0)


def test_soil_depth_takes_an_imperial_fields_centimetres() -> None:
    bed = POSITIVE["soil_depth_cm"]
    assert BY_KEY["soil_depth_cm"].validate(bed, 45.72) == 45.72  # 18 in


@pytest.mark.parametrize("text", ["#1A2B3C", "#1a2b3c", "#1A2B3C80"])
def test_colours_are_hex_text(text: str) -> None:
    assert BY_KEY["fill_color"].validate(RECT, text) == text.upper()


@pytest.mark.parametrize("text", ["1A2B3C", "#1A2B3", "#1A2B3C8", "red", "#GGGGGG", 0x1A2B3C])
def test_other_colour_forms_are_refused(text: object) -> None:
    with pytest.raises(PropertyRefused) as refused:
        BY_KEY["fill_color"].validate(RECT, text)
    assert refused.value.code == "invalid_value"


def test_choices_and_booleans_and_text() -> None:
    assert BY_KEY["fill_pattern"].validate(RECT, "GRASS") == "GRASS"
    with pytest.raises(PropertyRefused):
        BY_KEY["fill_pattern"].validate(RECT, "grass")
    house = POSITIVE["roof_style"]
    assert BY_KEY["roof_style"].validate(house, None) is None
    assert BY_KEY["roof_style"].validate(house, "hip") == "hip"
    with pytest.raises(PropertyRefused):
        BY_KEY["roof_style"].validate(house, "mansard")
    with pytest.raises(PropertyRefused):
        BY_KEY["label_visible"].validate(RECT, 1)
    plant = POSITIVE["frost_protection_needed"]
    assert BY_KEY["frost_protection_needed"].validate(plant, None) is None
    with pytest.raises(PropertyRefused):
        BY_KEY["name"].validate(RECT, 5)
    bed = POSITIVE["raised_bed_frame_material"]
    frame = BY_KEY["raised_bed_frame_material"]
    assert frame.validate(bed, None) is None
    assert frame.validate(bed, "CORTEN") == "CORTEN"
    for bad in ("Wood", "corten", 3):
        with pytest.raises(PropertyRefused):
            frame.validate(bed, bad)


def test_a_choice_refusal_writes_json_not_python() -> None:
    """The agent writes null, not None: the refusal names the choices its way."""
    with pytest.raises(PropertyRefused) as refused:
        BY_KEY["roof_style"].validate(POSITIVE["roof_style"], "mansard")
    assert "null" in str(refused.value) and "None" not in str(refused.value)
    assert '"mansard"' in str(refused.value)


def test_a_request_is_checked_as_a_whole() -> None:
    assert validate_request(RECT, {"name": "North", "fill_color": "#00ff00"}) == {
        "name": "North", "fill_color": "#00FF00"}
    with pytest.raises(PropertyRefused) as unknown:
        validate_request(RECT, {"name": "North", "colour": "#00FF00"})
    assert unknown.value.code == "unknown_property"
    with pytest.raises(PropertyRefused) as foreign:
        validate_request(RECT, {"name": "North", "roof_style": "hip"})
    assert foreign.value.code == "not_applicable"
    assert "list_object_properties" in foreign.value.message
    with pytest.raises(PropertyRefused) as unknown_key:
        spec_for("nope")
    assert str(unknown_key.value) == unknown_key.value.message


def test_describe_reports_type_limits_and_choices() -> None:
    row = BY_KEY["stroke_width"].describe(ItemFacts(kind="polyline", object_type="PATH"))
    assert row == {"key": "stroke_width", "type": "number", "minimum": 0.5, "maximum": 500.0,
                   "description": BY_KEY["stroke_width"].description}
    row = BY_KEY["roof_style"].describe(POSITIVE["roof_style"])
    assert row["choices"] == [None, "gable", "hip", "shed", "flat"] and row["nullable"] is True
    assert BY_KEY["spacing_radius_cm"].describe(POSITIVE["spacing_radius_cm"])["exclusive_minimum"]
    frame = BY_KEY["raised_bed_frame_material"].describe(POSITIVE["raised_bed_frame_material"])
    assert frame["choices"] == [None, "CORTEN", "STONE", "BRICK", "FLAGSTONE", "SLATE",
                                "CONCRETE", "CLAY", "TERRACOTTA"]
    assert frame["nullable"] is True


# ── The "shown for" rules: one object that has each property, one that does not ──

BED = ItemFacts(kind="rectangle", object_type="RAISED_BED", has_name=True, has_metadata=True,
                has_label_visible=True, has_fill_transform=True, is_bed=True,
                shows_height_field=True)
CONTAINER = ItemFacts(kind="circle", object_type="CONTAINER_ROUND", has_name=True,
                      has_metadata=True, is_bed=True, is_container=True)
HOUSE = ItemFacts(kind="rectangle", object_type="HOUSE", has_name=True, has_metadata=True)
GREENHOUSE = ItemFacts(kind="rectangle", object_type="GREENHOUSE", has_name=True,
                       has_metadata=True)
TREE = ItemFacts(kind="circle", object_type="TREE", has_name=True, has_metadata=True,
                 is_plant=True, paints_sprite=True)
GRAVEL = ItemFacts(kind="polyline", object_type="PATH", has_name=True,
                   has_fill_transform=True, path_fence_style="GRAVEL_PATH")
LIGHTS = ItemFacts(kind="polyline", object_type="STRING_LIGHTS", has_name=True,
                   has_fill_transform=True, path_fence_style="NONE")
TEXT = ItemFacts(kind="text", object_type="TEXT", has_name=True, has_label_visible=True,
                 has_metadata=True)
CALLOUT = ItemFacts(kind="callout", object_type="CALLOUT", has_name=True,
                    has_label_visible=True, has_metadata=True)
REFERENCE = ItemFacts(kind="reference_point", object_type="GENERIC_CIRCLE", has_name=True,
                      has_label_visible=True, has_metadata=True, has_fill_transform=True,
                      shows_height_field=True)
GROUP = ItemFacts(kind="group", has_name=True, has_label_visible=True, has_metadata=True)
SPRITE_RECT = ItemFacts(kind="rectangle", object_type="BENCH", has_fill_transform=True,
                        paints_sprite=True)
NOTHING = ItemFacts(kind="other")

POSITIVE: dict[str, ItemFacts] = {
    "name": RECT, "label_visible": RECT, "area_label_visible": RECT, "fill_color": RECT,
    "fill_pattern": RECT, "fill_pattern_angle_deg": RECT, "fill_pattern_scale": GRAVEL,
    "fill_pattern_offset_x_cm": RECT, "fill_pattern_offset_y_cm": RECT,
    "stroke_color": GRAVEL, "stroke_width": RECT, "stroke_style": GRAVEL,
    "path_fence_style": GRAVEL, "grid_enabled": BED, "grid_spacing_cm": CONTAINER,
    "soil_depth_cm": BED, "raised_bed_frame_material": BED,
    "container_material": CONTAINER, "container_drainage": CONTAINER,
    "container_height_cm": CONTAINER, "container_soil_volume_l": CONTAINER,
    "object_height_cm": BED, "roof_style": GREENHOUSE, "roof_pitch_deg": GREENHOUSE,
    "roof_overhang_cm": HOUSE, "windows_lit": HOUSE, "spacing_radius_cm": TREE,
    "frost_protection_needed": TREE, "text_content": CALLOUT, "font_family": TEXT,
    "font_size_cm": TEXT, "bold": TEXT, "italic": TEXT, "text_color": TEXT,
}

NEGATIVE: dict[str, ItemFacts] = {
    "name": TEXT, "label_visible": REFERENCE, "area_label_visible": GRAVEL,
    "fill_color": CALLOUT, "fill_pattern": REFERENCE, "fill_pattern_angle_deg": SPRITE_RECT,
    "fill_pattern_scale": LIGHTS, "fill_pattern_offset_x_cm": TEXT,
    "fill_pattern_offset_y_cm": NOTHING, "stroke_color": CALLOUT, "stroke_width": TEXT,
    "stroke_style": REFERENCE, "path_fence_style": LIGHTS, "grid_enabled": HOUSE,
    "grid_spacing_cm": RECT, "soil_depth_cm": CONTAINER, "raised_bed_frame_material": HOUSE,
    "container_material": BED,
    "container_drainage": HOUSE, "container_height_cm": BED,
    "container_soil_volume_l": TREE, "object_height_cm": REFERENCE,
    "roof_style": BED, "roof_pitch_deg": GROUP, "roof_overhang_cm": GREENHOUSE,
    "windows_lit": GREENHOUSE, "spacing_radius_cm": CONTAINER,
    "frost_protection_needed": ItemFacts(kind="rectangle", object_type="TREE", is_plant=True),
    "text_content": RECT, "font_family": CALLOUT, "font_size_cm": RECT, "bold": CALLOUT,
    "italic": GROUP, "text_color": CALLOUT,
}


def test_a_callout_has_no_label_switch() -> None:
    """A callout draws no name label and saves no label_visible (#816 review)."""
    assert not BY_KEY["label_visible"].applies(CALLOUT)
    assert BY_KEY["name"].applies(CALLOUT)


def test_a_raised_bed_is_the_one_sprite_with_the_pattern_transform() -> None:
    """#1322: a raised bed paints a 2D sprite, yet its 3D soil shows the item's fill,
    so the pattern transform (and its own frame material) stay editable."""
    sprite_bed = ItemFacts(kind="rectangle", object_type="RAISED_BED",
                           has_metadata=True, has_fill_transform=True, is_bed=True,
                           paints_sprite=True)
    keys = {spec.key for spec in properties_for(sprite_bed)}
    assert {"fill_pattern_angle_deg", "fill_pattern_scale",
            "fill_pattern_offset_x_cm", "fill_pattern_offset_y_cm",
            "raised_bed_frame_material"} <= keys
    assert "fill_pattern_scale" not in {spec.key for spec in properties_for(SPRITE_RECT)}


def test_every_key_has_a_rule_case() -> None:
    assert set(POSITIVE) == set(BY_KEY) == set(NEGATIVE)


def test_a_greenhouse_gets_roof_style_and_pitch_but_no_overhang_or_windows() -> None:
    assert BY_KEY["roof_style"].applies(GREENHOUSE)
    assert BY_KEY["roof_pitch_deg"].applies(GREENHOUSE)
    assert not BY_KEY["roof_overhang_cm"].applies(GREENHOUSE)
    assert not BY_KEY["windows_lit"].applies(GREENHOUSE)
    # The opaque buildings keep all four.
    assert all(BY_KEY[key].applies(HOUSE) for key in (
        "roof_style", "roof_pitch_deg", "roof_overhang_cm", "windows_lit"))


@pytest.mark.parametrize("key", list(BY_KEY))
def test_the_rule_holds_for_one_object_and_not_another(key: str) -> None:
    spec = BY_KEY[key]
    assert spec.applies(POSITIVE[key]), f"{key} applies to {POSITIVE[key]}"
    assert not spec.applies(NEGATIVE[key]), f"{key} does not apply to {NEGATIVE[key]}"


def test_a_reference_point_a_group_and_a_text_note_keep_their_own_panels() -> None:
    assert properties_for(REFERENCE) == ()
    assert properties_for(GROUP) == ()
    assert {s.key for s in properties_for(TEXT)} == {
        "text_content", "font_family", "font_size_cm", "bold", "italic", "text_color"}
    assert {s.key for s in properties_for(CALLOUT)} == {"name", "text_content"}  # no label: #816
