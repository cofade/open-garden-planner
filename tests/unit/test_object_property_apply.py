"""#816 - the one applicator of the property table (``ui/object_property_apply.py``).

The whole table round-trips: for every key, set it through
``apply_object_properties``, read it back with ``read_property``, undo once and
read the old value again. A request is checked as a whole (a refusal changes
nothing and pushes nothing), three objects with two properties are one undo step,
and a value that is already set is no command.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
from PyQt6.QtCore import QPointF
from PyQt6.QtGui import QColor

from open_garden_planner.core.commands import CommandManager, CompoundCommand
from open_garden_planner.core.fill_patterns import FillPattern
from open_garden_planner.core.object_properties import BY_KEY, PropertyRefused
from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.ui import object_property_apply as apply_mod
from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
from open_garden_planner.ui.canvas.items import (
    CalloutItem,
    CircleItem,
    GroupItem,
    PolylineItem,
    RectangleItem,
    TextItem,
)
from open_garden_planner.ui.object_property_apply import (
    apply_object_properties,
    color_from_text,
    color_to_text,
    list_properties,
    property_command,
    read_property,
)


@pytest.fixture()
def scene(qtbot) -> CanvasScene:
    return CanvasScene(width_cm=5000, height_cm=3000)


def _add(scene: CanvasScene, item: Any) -> Any:
    scene.addItem(item)
    return item


MAKERS: dict[str, Callable[[], Any]] = {
    "rect": lambda: RectangleItem(0, 0, 400, 300),
    "bed": lambda: RectangleItem(0, 0, 400, 300, object_type=ObjectType.RAISED_BED),
    "container": lambda: CircleItem(800, 800, 60, object_type=ObjectType.CONTAINER_ROUND),
    "house": lambda: RectangleItem(0, 0, 800, 600, object_type=ObjectType.HOUSE),
    "tree": lambda: CircleItem(500, 500, 80, object_type=ObjectType.TREE),
    "path": lambda: PolylineItem([QPointF(0, 0), QPointF(300, 0)], object_type=ObjectType.PATH),
    "text": lambda: TextItem(200, 200, content="Hello"),
    "callout": lambda: CalloutItem(QPointF(0, 0), QPointF(80, -60), content="Look"),
}

# key -> (object, a new value in the agent's form, the value read back)
CASES: dict[str, tuple[str, Any, Any]] = {
    "name": ("bed", "North", "North"),
    "label_visible": ("bed", False, False),
    "area_label_visible": ("rect", True, True),
    "fill_color": ("rect", "#102030", "#102030"),
    "fill_pattern": ("rect", "GRASS", "GRASS"),
    "fill_pattern_angle_deg": ("rect", 30, 30.0),
    "fill_pattern_scale": ("rect", 2.5, 2.5),
    "fill_pattern_offset_x_cm": ("rect", -12.5, -12.5),
    "fill_pattern_offset_y_cm": ("rect", 40, 40.0),
    "stroke_color": ("path", "#10203080", "#10203080"),
    "stroke_width": ("path", 120, 120.0),
    "stroke_style": ("rect", "DASH_DOT", "DASH_DOT"),
    "path_fence_style": ("path", "GRAVEL_PATH", "GRAVEL_PATH"),
    "grid_enabled": ("bed", True, True),
    "grid_spacing_cm": ("bed", 45, 45.0),
    "soil_depth_cm": ("bed", 45, 45),
    "raised_bed_frame_material": ("bed", "CORTEN", "CORTEN"),
    "container_material": ("container", "metal", "metal"),
    "container_drainage": ("container", False, False),
    "container_height_cm": ("container", 55, 55.0),
    "container_soil_volume_l": ("container", 12.5, 12.5),
    "object_height_cm": ("bed", 80, 80.0),
    "roof_style": ("house", "hip", "hip"),
    "roof_pitch_deg": ("house", 40, 40.0),
    "roof_overhang_cm": ("house", 0, 0.0),
    "windows_lit": ("house", True, True),
    "spacing_radius_cm": ("tree", 65, 65.0),
    "frost_protection_needed": ("tree", True, True),
    "text_content": ("callout", "Goodbye", "Goodbye"),
    "font_family": ("text", "Courier New", "Courier New"),
    "font_size_cm": ("text", 100, None),  # snaps to a whole point: checked separately
    "bold": ("text", True, True),
    "italic": ("text", True, True),
    "text_color": ("text", "#C00000", "#C00000"),
}


def test_the_applicator_covers_exactly_the_table() -> None:
    assert set(apply_mod._ACCESS) == set(BY_KEY) == set(CASES)


@pytest.mark.parametrize("key", list(CASES))
def test_every_key_sets_reads_back_and_undoes_in_one_step(scene: CanvasScene, key: str) -> None:
    kind, value, expected = CASES[key]
    item = _add(scene, MAKERS[kind]())
    manager = CommandManager()
    old = read_property(item, key)

    manager.execute(apply_object_properties([item], {key: value}))

    after = read_property(item, key)
    if expected is None:
        assert after != old and abs(after - value) < 2.0, "snapped to the nearest point"
    else:
        assert after == expected
    assert manager.undo_depth == 1
    assert manager.undo_description == f"Change {BY_KEY[key].undo_label}"
    manager.undo()
    assert read_property(item, key) == old
    manager.redo()
    assert read_property(item, key) == after


def test_three_objects_two_properties_are_one_undo_step(scene: CanvasScene) -> None:
    beds = [_add(scene, MAKERS["bed"]()) for _ in range(3)]
    manager = CommandManager()
    command = apply_object_properties(beds, {"name": "North", "fill_color": "#00FF00"})
    assert isinstance(command, CompoundCommand) and len(command.commands) == 6
    manager.execute(command)
    assert manager.undo_depth == 1
    assert [b.name for b in beds] == ["North"] * 3
    assert {color_to_text(b.fill_color) for b in beds} == {"#00FF00"}
    manager.undo()
    assert [b.name for b in beds] == [""] * 3
    assert {color_to_text(b.fill_color) for b in beds} != {"#00FF00"}


def test_the_undo_label_names_one_property_or_says_properties(scene: CanvasScene) -> None:
    """Live dogfood of #816: a two-key edit was labelled with its first key alone
    ("Change name"). Several properties get the generic label; one property on
    several objects keeps that property's own."""
    beds = [_add(scene, MAKERS["bed"]()) for _ in range(2)]
    two_keys = apply_object_properties(beds[:1], {"name": "North", "fill_color": "#00FF00"})
    assert two_keys.description == "Change properties"
    one_key = apply_object_properties(beds, {"name": "North"})
    assert isinstance(one_key, CompoundCommand)
    assert one_key.description == f"Change {BY_KEY['name'].undo_label}"


def test_the_four_pattern_values_are_one_command(scene: CanvasScene) -> None:
    rect = _add(scene, MAKERS["rect"]())
    command = apply_object_properties([rect], {
        "fill_pattern_angle_deg": 15, "fill_pattern_scale": 3,
        "fill_pattern_offset_x_cm": 1, "fill_pattern_offset_y_cm": 2,
    })
    assert not isinstance(command, CompoundCommand)
    command.execute()
    t = rect.fill_transform
    assert (t.angle_deg, t.scale, t.offset_x_cm, t.offset_y_cm) == (15, 3, 1, 2)


def test_a_refusal_changes_nothing(scene: CanvasScene) -> None:
    bed = _add(scene, MAKERS["bed"]())
    house = _add(scene, MAKERS["house"]())
    for values, code in (
        ({"name": "X", "roof_style": "hip"}, "not_applicable"),  # the bed has no roof
        ({"name": "X", "stroke_width": 99}, "out_of_range"),
        ({"name": "X", "colour": "#000000"}, "unknown_property"),
        ({"name": "X", "fill_color": "green"}, "invalid_value"),
    ):
        with pytest.raises(PropertyRefused) as refused:
            apply_object_properties([house, bed], values)
        assert refused.value.code == code
        assert bed.name == "" and house.name == "", "nothing half-applied"
    with pytest.raises(PropertyRefused) as empty:
        apply_object_properties([], {"name": "X"})
    assert empty.value.code == "no_items"
    with pytest.raises(PropertyRefused) as none:
        apply_object_properties([bed], {})
    assert none.value.code == "no_properties"


def test_a_value_already_set_is_no_command(scene: CanvasScene) -> None:
    bed = _add(scene, MAKERS["bed"]())
    bed.name = "North"
    assert property_command(bed, "name", "North") is None
    with pytest.raises(PropertyRefused) as refused:
        apply_object_properties([bed], {"name": "North", "grid_enabled": bed.grid_enabled})
    assert refused.value.code == "unchanged"
    other = _add(scene, MAKERS["bed"]())
    command = apply_object_properties([bed, other], {"name": "North"})
    assert not isinstance(command, CompoundCommand), "only the object that changes"


def test_a_live_edit_passes_the_value_it_started_from(scene: CanvasScene) -> None:
    bed = _add(scene, MAKERS["bed"]())
    bed.name = "Typed"  # the Name field has already written the item
    command = property_command(bed, "name", "Typed", old="")
    assert command is not None
    manager = CommandManager()
    manager.register_applied(command)
    manager.undo()
    assert bed.name == ""


def test_the_items_own_value_forms_are_accepted(scene: CanvasScene) -> None:
    rect = _add(scene, MAKERS["rect"]())
    command = property_command(rect, "fill_color", QColor(1, 2, 3))
    assert command is not None
    command.execute()
    assert color_to_text(rect.fill_color) == "#010203"
    command = property_command(rect, "fill_pattern", FillPattern.WATER)
    assert command is not None
    command.execute()
    assert rect.fill_pattern is FillPattern.WATER


def test_colours_cross_as_rgba_text(qtbot) -> None:
    colour = color_from_text("#10203080")
    assert (colour.red(), colour.green(), colour.blue(), colour.alpha()) == (16, 32, 48, 128)
    assert color_to_text(colour) == "#10203080"
    assert color_to_text(QColor(16, 32, 48)) == "#102030"


def test_listing_names_every_property_with_its_value(scene: CanvasScene) -> None:
    house = _add(scene, MAKERS["house"]())
    rows = {row["key"]: row for row in list_properties(house)}
    assert {"name", "fill_color", "roof_style", "roof_pitch_deg", "windows_lit"} <= set(rows)
    assert "grid_enabled" not in rows and "font_family" not in rows
    assert rows["roof_style"]["value"] is None and rows["roof_style"]["nullable"]
    assert rows["fill_color"]["value"].startswith("#")


def test_a_group_a_text_note_and_a_reference_point_keep_their_own_panels(scene: CanvasScene) -> None:
    group = _add(scene, GroupItem())
    assert list_properties(group) == []
    text = _add(scene, MAKERS["text"]())
    with pytest.raises(PropertyRefused) as refused:
        property_command(text, "name", "X")
    assert refused.value.code == "not_applicable"
    from open_garden_planner.core.reference_points import MARKER

    reference = _add(scene, CircleItem(0, 0, 5, metadata={MARKER: True}))
    assert apply_mod.item_facts(reference).kind == "reference_point"
    assert list_properties(reference) == []


# ── Type change ──────────────────────────────────────────────────────────


def test_a_type_change_resets_the_look_and_is_one_step(scene: CanvasScene) -> None:
    from open_garden_planner.core.object_types import get_style
    from open_garden_planner.ui.object_property_apply import object_type_command

    rects = [_add(scene, MAKERS["rect"]()) for _ in range(2)]
    manager = CommandManager()
    manager.execute(object_type_command(rects, ObjectType.GARDEN_BED))
    style = get_style(ObjectType.GARDEN_BED)
    assert manager.undo_depth == 1
    for rect in rects:
        assert rect.object_type is ObjectType.GARDEN_BED
        assert rect.fill_pattern == style.fill_pattern
        assert color_to_text(rect.fill_color) == color_to_text(style.fill_color)
    manager.undo()
    assert {r.object_type for r in rects} == {ObjectType.GENERIC_RECTANGLE}


def test_a_type_change_clears_the_explicit_fill_marker_and_undo_restores_it(
    scene: CanvasScene,
) -> None:
    """#1215: a new type's default fill is not an explicit choice."""
    from open_garden_planner.ui.object_property_apply import (
        FILL_COLOR_EXPLICIT_KEY,
        object_type_command,
    )

    item = _add(scene, CircleItem(300, 300, 100, object_type=ObjectType.TREE))
    item.fill_color = QColor("#3366cc")
    item.metadata[FILL_COLOR_EXPLICIT_KEY] = True
    before = color_to_text(item.fill_color)

    manager = CommandManager()
    manager.execute(object_type_command([item], ObjectType.SHRUB))
    assert item.object_type is ObjectType.SHRUB
    assert FILL_COLOR_EXPLICIT_KEY not in item.metadata

    manager.undo()
    assert item.object_type is ObjectType.TREE
    assert item.metadata[FILL_COLOR_EXPLICIT_KEY] is True
    assert color_to_text(item.fill_color) == before


def test_several_lines_change_type_in_one_step(scene: CanvasScene) -> None:
    from open_garden_planner.ui.object_property_apply import object_type_command

    lines = [_add(scene, MAKERS["path"]()) for _ in range(3)]
    manager = CommandManager()
    manager.execute(object_type_command(lines, ObjectType.FENCE))
    assert manager.undo_depth == 1
    assert {line.object_type for line in lines} == {ObjectType.FENCE}
    manager.undo()
    assert {line.object_type for line in lines} == {ObjectType.PATH}


def test_a_type_change_is_refused_for_a_foreign_type_or_kind(scene: CanvasScene) -> None:
    from open_garden_planner.ui.object_property_apply import object_type_command

    rect = _add(scene, MAKERS["rect"]())
    text = _add(scene, MAKERS["text"]())
    for items, kind, code in (([rect], ObjectType.TREE, "not_applicable"),
                              ([rect, text], ObjectType.LAWN, "not_applicable"),
                              ([rect], ObjectType.GENERIC_RECTANGLE, "unchanged"),
                              ([], ObjectType.LAWN, "no_items")):
        with pytest.raises(PropertyRefused) as refused:
            object_type_command(items, kind)
        assert refused.value.code == code
    assert rect.object_type is ObjectType.GENERIC_RECTANGLE


@pytest.mark.parametrize("order", ["preset_first", "width_first"])
def test_a_preset_and_a_width_in_one_request_do_not_depend_on_key_order(
    scene: CanvasScene, order: str
) -> None:
    path = _add(scene, MAKERS["path"]())
    values = {"path_fence_style": "GRAVEL_PATH", "stroke_width": 120}
    if order == "width_first":
        values = dict(reversed(list(values.items())))
    manager = CommandManager()
    old_width = path.stroke_width
    manager.execute(apply_object_properties([path], values))
    assert path.path_fence_style.name == "GRAVEL_PATH"
    assert path.stroke_width == 120.0, "the request's width wins over the preset's"
    assert manager.undo_depth == 1
    manager.undo()
    assert path.path_fence_style.name == "NONE" and path.stroke_width == old_width


def test_an_unchanged_legacy_date_stays_editable(scene: CanvasScene) -> None:
    from open_garden_planner.ui.object_property_apply import lifetime_date_command

    plant = _add(scene, CircleItem(0, 0, 30, object_type=ObjectType.SHRUB, metadata={
        "plant_instance": {"planting_date": "1500-01-01"}}))
    assert lifetime_date_command(plant, "planting_date", "1500-01-01") is None
    with pytest.raises(PropertyRefused):
        lifetime_date_command(plant, "planting_date", "1501-01-01")
