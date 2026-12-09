"""A gardener edits a plant's 3D recipe end to end (#1040, FR-RECIPE-03/06/07, §8.10).

The user path: select a tree, change its recipe in the Properties panel, see the 2D
sprite follow the palette, undo and redo, save the plan, reopen it, and find the same
recipe in the panel and in the 3D snapshot.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from PyQt6.QtWidgets import QSpinBox

from open_garden_planner.core.commands import SetPlantRecipeCommand
from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.core.project import ProjectManager
from open_garden_planner.core.scene3d import PARAM_TRAITS3D_OVERRIDE
from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
from open_garden_planner.ui.canvas.canvas_view import CanvasView
from open_garden_planner.ui.canvas.items.circle_item import CircleItem
from open_garden_planner.ui.panels import PropertiesPanel
from open_garden_planner.ui.view3d.snapshot import snapshot_records
from tests.integration.test_plant_recipe_panel import _field, _mean_rgb, _reset_button


def _tree(scene: CanvasScene) -> CircleItem:
    item = CircleItem(300, 300, 150, object_type=ObjectType.TREE)
    item.plant_species = "Quercus robur"
    scene.addItem(item)
    return item


def test_edit_tint_undo_redo_save_and_reopen(qtbot, tmp_path: Path) -> None:
    view = CanvasView(CanvasScene(width_cm=5000, height_cm=3000))
    qtbot.addWidget(view)
    panel = PropertiesPanel(command_manager=view.command_manager)
    qtbot.addWidget(panel)
    scene = view.scene()
    item = _tree(scene)
    manager = view.command_manager
    panel.set_selected_items([item])

    # 1. the panel edit is ONE undo step and reaches the 3D snapshot
    stems = _field(panel, "Basal stems")
    assert isinstance(stems, QSpinBox)
    depth = manager.undo_depth
    stems.setValue(3)
    assert manager.undo_depth == depth + 1
    record = snapshot_records(scene)[str(item.item_id)]
    assert '"basal_stems":3' in record.params[PARAM_TRAITS3D_OVERRIDE]

    # 2. a palette recipe tints the 2D sprite; undo and redo take it back and forth
    plain = _mean_rgb(view, item)
    manager.execute(SetPlantRecipeCommand(item, {"branching": {"basal_stems": 3},
                                                  "palette": "redleaf"}))
    red = _mean_rgb(view, item)
    assert red[0] > plain[0] + 1.0 and red[1] < plain[1] - 1.0
    manager.undo()
    assert _mean_rgb(view, item) == pytest.approx(plain)
    manager.redo()
    assert _mean_rgb(view, item) == pytest.approx(red)

    # 3. save, reopen in a fresh plan: the recipe, the tint and the panel agree
    path = tmp_path / "recipe.ogp"
    ProjectManager().save(scene, path)
    reopened_view = CanvasView(CanvasScene(width_cm=5000, height_cm=3000))
    qtbot.addWidget(reopened_view)
    ProjectManager().load(reopened_view.scene(), path)
    reopened = next(
        i for i in reopened_view.scene().items()
        if getattr(i, "object_type", None) is ObjectType.TREE
    )
    assert (
        snapshot_records(reopened_view.scene())[str(reopened.item_id)].params[
            PARAM_TRAITS3D_OVERRIDE
        ]
        == snapshot_records(scene)[str(item.item_id)].params[PARAM_TRAITS3D_OVERRIDE]
    )
    again = _mean_rgb(reopened_view, reopened)  # not pixel-equal: another view's scale
    assert again == pytest.approx(red, rel=0.02)
    assert again[0] > plain[0] + 1.0 and again[1] < plain[1] - 1.0
    reopened_panel = PropertiesPanel(command_manager=reopened_view.command_manager)
    qtbot.addWidget(reopened_panel)
    reopened_panel.set_selected_items([reopened])
    shown = _field(reopened_panel, "Basal stems")
    assert isinstance(shown, QSpinBox) and shown.value() == 3
    assert _reset_button(reopened_panel).isEnabled()

    # 4. "Reset to species default" is one more undo step and clears the specimen recipe
    before = reopened_view.command_manager.undo_depth
    _reset_button(reopened_panel).click()
    assert reopened_view.command_manager.undo_depth == before + 1
    assert PARAM_TRAITS3D_OVERRIDE not in snapshot_records(
        reopened_view.scene()
    )[str(reopened.item_id)].params
