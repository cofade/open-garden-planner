"""The Properties panel's 3D recipe section: show, edit (one undo step), reset (FR-RECIPE-06)."""

from __future__ import annotations

import pytest
from PyQt6.QtWidgets import QComboBox, QDoubleSpinBox, QLabel, QPushButton, QSpinBox

from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
from open_garden_planner.ui.canvas.canvas_view import CanvasView
from open_garden_planner.ui.canvas.items.circle_item import CircleItem
from open_garden_planner.ui.canvas.items.rectangle_item import RectangleItem
from open_garden_planner.ui.panels import PropertiesPanel


@pytest.fixture()
def canvas(qtbot) -> CanvasView:
    view = CanvasView(CanvasScene(width_cm=5000, height_cm=3000))
    qtbot.addWidget(view)
    return view


@pytest.fixture()
def panel(qtbot, canvas: CanvasView) -> PropertiesPanel:
    p = PropertiesPanel(command_manager=canvas.command_manager)
    qtbot.addWidget(p)
    return p


def _field(panel: PropertiesPanel, label_text: str):
    form = panel._form_layout
    for i in range(form.rowCount()):
        label = form.itemAt(i, form.ItemRole.LabelRole)
        field = form.itemAt(i, form.ItemRole.FieldRole)
        if label is None or field is None:
            continue
        w = label.widget()
        if isinstance(w, QLabel) and label_text in w.text():
            return field.widget()
    return None


def _reset_button(panel: PropertiesPanel) -> QPushButton:
    for b in panel.findChildren(QPushButton):
        if "Reset to species default" in b.text():
            return b
    raise AssertionError("no reset button")


def _tree(canvas: CanvasView) -> CircleItem:
    item = CircleItem(300, 300, 150, object_type=ObjectType.TREE)
    item.plant_species = "Quercus robur"
    canvas.scene().addItem(item)
    return item


def _instance_override(item: CircleItem):
    inst = item.metadata.get("plant_instance")
    return inst.get("traits3d_override") if isinstance(inst, dict) else None


def test_section_shows_the_effective_recipe(canvas, panel) -> None:
    item = _tree(canvas)
    item.metadata["plant_species"] = {
        "common_name": "Oak",
        "traits3d_override": {"branching": {"basal_stems": 3}},
    }
    panel.set_selected_items([item])
    stems = _field(panel, "Basal stems")
    assert isinstance(stems, QSpinBox) and stems.value() == 3  # species layer shown
    assert isinstance(_field(panel, "Growth form"), QComboBox)
    assert isinstance(_field(panel, "Fork height"), QDoubleSpinBox)
    assert not _reset_button(panel).isEnabled()


def test_non_recipe_items_get_no_section(canvas, panel) -> None:
    bed = RectangleItem(100, 100, 400, 300, object_type=ObjectType.RAISED_BED)
    canvas.scene().addItem(bed)
    panel.set_selected_items([bed])
    assert _field(panel, "Basal stems") is None


def test_an_edit_is_one_undo_step_and_undo_restores(canvas, panel) -> None:
    item = _tree(canvas)
    panel.set_selected_items([item])
    manager = canvas.command_manager
    stems = _field(panel, "Basal stems")
    depth = manager.undo_depth
    stems.setValue(3)
    assert _instance_override(item) == {"branching": {"basal_stems": 3}}
    assert manager.undo_depth == depth + 1
    assert _reset_button(panel).isEnabled()

    _field(panel, "Fork height").setValue(20)
    assert _instance_override(item)["branching"] == {
        "basal_stems": 3,
        "fork_height_share": pytest.approx(0.2),
    }
    manager.undo()
    assert _instance_override(item) == {"branching": {"basal_stems": 3}}
    manager.undo()
    assert _instance_override(item) is None
    panel.set_selected_items([item])  # the app refreshes the form after history moves
    assert stems.value() == 1  # the widget follows undo
    assert not _reset_button(panel).isEnabled()


def test_reset_clears_the_specimen_and_keeps_the_species(canvas, panel) -> None:
    item = _tree(canvas)
    item.metadata["plant_species"] = {"traits3d_override": {"branching": {"basal_stems": 2}}}
    panel.set_selected_items([item])
    stems = _field(panel, "Basal stems")
    stems.setValue(5)
    assert _instance_override(item) == {"branching": {"basal_stems": 5}}
    depth = canvas.command_manager.undo_depth
    _reset_button(panel).click()
    assert _instance_override(item) is None
    assert canvas.command_manager.undo_depth == depth + 1
    assert stems.value() == 2  # back to the species recipe
    canvas.command_manager.undo()
    panel.set_selected_items([item])
    assert _instance_override(item) == {"branching": {"basal_stems": 5}}
    assert stems.value() == 5


def test_archetype_and_lean_edits_store_valid_fields(canvas, panel) -> None:
    item = _tree(canvas)
    panel.set_selected_items([item])
    combo = _field(panel, "Growth form")
    target = next(i for i in range(combo.count()) if combo.itemData(i) == "mound")
    combo.setCurrentIndex(target)
    _field(panel, "Canopy lean direction").setValue(90)
    _field(panel, "Canopy lean:").setValue(30)
    override = _instance_override(item)
    assert override["archetype"] == "mound"
    assert override["crown"]["lobe_bias_az_deg"] == pytest.approx(90.0)
    assert override["crown"]["lobe_bias_strength"] == pytest.approx(0.3)


def test_the_edit_moves_the_3d_record_signature(canvas, panel) -> None:
    from open_garden_planner.core.scene3d import PARAM_TRAITS3D_OVERRIDE
    from open_garden_planner.ui.view3d.snapshot import snapshot_records

    item = _tree(canvas)
    panel.set_selected_items([item])
    _field(panel, "Basal stems").setValue(4)
    records = snapshot_records(canvas.scene())
    recipes = [r.params.get(PARAM_TRAITS3D_OVERRIDE) for r in records.values()]
    assert any(isinstance(x, str) and '"basal_stems":4' in x for x in recipes)


def _mean_rgb(canvas: CanvasView, item: CircleItem) -> tuple[float, float, float]:
    from PyQt6.QtCore import QRectF
    from PyQt6.QtGui import QColor, QImage, QPainter

    image = QImage(200, 200, QImage.Format.Format_ARGB32)
    image.fill(0)
    painter = QPainter(image)
    canvas.scene().render(painter, QRectF(0, 0, 200, 200), item.sceneBoundingRect())
    painter.end()
    total = [0.0, 0.0, 0.0]
    count = 0
    for y in range(200):
        for x in range(200):
            c = QColor.fromRgba(image.pixel(x, y))
            if c.alpha() > 200:
                total[0] += c.red()
                total[1] += c.green()
                total[2] += c.blue()
                count += 1
    assert count > 1000
    return (total[0] / count, total[1] / count, total[2] / count)


def test_an_overridden_palette_tints_the_2d_sprite(canvas, panel) -> None:
    from open_garden_planner.core.commands import SetPlantRecipeCommand

    item = _tree(canvas)
    before = _mean_rgb(canvas, item)
    canvas.command_manager.execute(SetPlantRecipeCommand(item, {"palette": "redleaf"}))
    after = _mean_rgb(canvas, item)
    assert after[0] > before[0] + 1.0, (before, after)  # redder
    assert after[1] < before[1] - 1.0, (before, after)  # less green
    canvas.command_manager.undo()
    assert _mean_rgb(canvas, item) == pytest.approx(before)


def test_the_users_fill_colour_wins_over_the_recipe_tint(canvas) -> None:
    from PyQt6.QtGui import QColor

    item = _tree(canvas)
    item.metadata["plant_instance"] = {"traits3d_override": {"palette": "redleaf"}}
    assert item._plant_tint() is not None
    item.fill_color = QColor("#3366cc")
    assert item._plant_tint().name() == "#3366cc"


def test_choosing_the_type_default_fill_is_explicit_and_survives_undo_and_reload(
    canvas, tmp_path
) -> None:
    """FR-RECIPE-07 (#1215): an explicitly chosen default colour wins over the tint.

    The style command records the choice, so the recipe tint cannot re-apply when the
    chosen colour happens to equal the type's default. One undo step restores both the
    colour and the marker, and the marker survives save/load.
    """
    from PyQt6.QtGui import QColor

    from open_garden_planner.core.commands import SetPlantRecipeCommand
    from open_garden_planner.core.object_types import get_style
    from open_garden_planner.core.project import ProjectManager
    from open_garden_planner.ui.object_property_apply import property_command

    item = _tree(canvas)
    canvas.command_manager.execute(SetPlantRecipeCommand(item, {"palette": "redleaf"}))
    default = QColor(get_style(item.object_type).fill_color)
    different = QColor("#3366cc")

    # The user first chooses a different colour, then the type's default one.
    first = property_command(item, "fill_color", different.name())
    assert first is not None
    canvas.command_manager.execute(first)
    assert item._plant_tint().name() == different.name()

    command = property_command(item, "fill_color", default.name())
    assert command is not None
    canvas.command_manager.execute(command)
    assert item.metadata["fill_color_explicit"] is True
    assert item._plant_tint().name() == default.name()  # not the recipe tint

    canvas.command_manager.undo()
    assert item.metadata["fill_color_explicit"] is True  # the different colour is explicit too
    assert item._plant_tint().name() == different.name()
    canvas.command_manager.undo()  # back to the untouched default: no marker
    assert "fill_color_explicit" not in item.metadata
    assert item._plant_tint().name() != default.name()  # the recipe tint is back
    canvas.command_manager.redo()
    canvas.command_manager.redo()

    path = tmp_path / "explicit-fill.ogp"
    manager = ProjectManager()
    manager.save(canvas.scene(), path)
    manager.load(canvas.scene(), path)
    loaded = next(
        it for it in canvas.scene().items()
        if getattr(it, "item_id", None) == item.item_id
    )
    assert loaded.metadata["fill_color_explicit"] is True
    assert loaded._plant_tint().name() == default.name()


def test_repeated_paints_reuse_the_tint_and_a_recipe_change_invalidates_it(
    canvas, monkeypatch
) -> None:
    """§8.9.14: paint state is kept, not rebuilt in a paint (review P1a)."""
    from open_garden_planner.core.commands import SetPlantRecipeCommand
    from open_garden_planner.core.plant_art import recipe_edit

    item = _tree(canvas)
    calls = [0]
    real = recipe_edit.recipe_tint_hex

    def counting(*args, **kwargs):
        calls[0] += 1
        return real(*args, **kwargs)

    monkeypatch.setattr(recipe_edit, "recipe_tint_hex", counting)
    item.metadata["plant_species"] = {"common_name": "Oak"}
    for _ in range(5):
        item._plant_tint()
    assert calls[0] == 1  # five paints, one computation

    canvas.command_manager.execute(SetPlantRecipeCommand(item, {"palette": "redleaf"}))
    first = item._plant_tint()
    assert calls[0] == 2  # the recipe change invalidated it
    for _ in range(3):
        assert item._plant_tint() is first
    assert calls[0] == 2
    canvas.command_manager.undo()
    item._plant_tint()
    assert calls[0] == 3  # and so did the undo

    item.plant_species = "Malus domestica"  # a species change
    item._plant_tint()
    assert calls[0] == 4


def test_the_recipe_handlers_refuse_a_locked_layer_or_group_member(canvas, panel) -> None:
    """The panel mirrors the agent path's locked-layer / group refusals (review P1d)."""
    from open_garden_planner.ui.canvas.items.group_item import GroupItem

    item = _tree(canvas)
    manager = canvas.command_manager
    depth = manager.undo_depth
    layer = canvas.scene().layers[0]
    item.layer_id = layer.id
    item.metadata["plant_instance"] = {"traits3d_override": {"palette": "redleaf"}}
    layer.locked = True
    try:
        panel._on_recipe_field_changed(item, ("branching", "basal_stems"), 3)
        panel._on_recipe_reset(item)
    finally:
        layer.locked = False
    assert manager.undo_depth == depth
    assert item.metadata["plant_instance"]["traits3d_override"] == {"palette": "redleaf"}

    # Unlocked, the same call goes through.
    panel._on_recipe_reset(item)
    assert manager.undo_depth == depth + 1

    member = _tree(canvas)
    group = GroupItem()
    canvas.scene().addItem(group)
    group.addToGroup(member)
    before = manager.undo_depth
    panel._on_recipe_field_changed(member, ("branching", "basal_stems"), 3)
    assert manager.undo_depth == before


def test_stem_fork_and_lean_controls_are_offered_only_where_the_build_reads_them(
    canvas, panel
) -> None:
    """Only the canopy builder reads stems, fork and lean; for a bush they would change
    nothing in 3D, so the panel disables them (and enables them again for a tree)."""
    item = _tree(canvas)
    labels = ("Basal stems", "Fork height", "Canopy lean direction", "Canopy lean:")
    panel.set_selected_items([item])
    assert all(_field(panel, text).isEnabled() for text in labels)  # a tree: all used

    item.metadata["plant_instance"] = {"traits3d_override": {"archetype": "mound"}}
    panel.set_selected_items([item])
    assert not any(_field(panel, text).isEnabled() for text in labels)
    assert "Tree (canopy)" in _field(panel, "Basal stems").toolTip()

    item.metadata["plant_instance"] = {"traits3d_override": {"archetype": "canopy"}}
    panel.set_selected_items([item])
    assert all(_field(panel, text).isEnabled() for text in labels)
    assert "Tree (canopy)" not in _field(panel, "Basal stems").toolTip()


def test_the_agent_read_returns_what_the_panel_shows(canvas, panel) -> None:
    """``get_plant_details`` carries the recipe: the stored layers and the effective
    recipe, the same numbers the panel's spin boxes hold."""
    from open_garden_planner.ui.plant_details_apply import read_plant_details

    item = _tree(canvas)
    item.metadata["plant_species"] = {"common_name": "Oak"}
    item.metadata["plant_instance"] = {
        "traits3d_override": {"branching": {"basal_stems": 3, "fork_height_share": 0.2}}
    }
    panel.set_selected_items([item])
    recipe = read_plant_details(item)["recipe"]
    assert recipe["specimen"] == {"branching": {"basal_stems": 3, "fork_height_share": 0.2}}
    assert recipe["species"] is None
    effective = recipe["effective"]
    assert effective["basal_stems"] == _field(panel, "Basal stems").value() == 3
    assert effective["fork_height_share"] * 100 == _field(panel, "Fork height").value()
    assert effective["structure_fields_used"] is True

    item.metadata["plant_instance"] = {"traits3d_override": {"archetype": "mound"}}
    assert read_plant_details(item)["recipe"]["effective"]["structure_fields_used"] is False

    rect = RectangleItem(0, 0, 100, 100, object_type=ObjectType.GENERIC_RECTANGLE)
    canvas.scene().addItem(rect)
    from open_garden_planner.core.plant_art.recipe_edit import read_plant_recipe

    assert read_plant_recipe(rect) is None
