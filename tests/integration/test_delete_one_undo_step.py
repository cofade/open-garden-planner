"""Deleting is ONE undo step, in the GUI and for agents (#813, ADR-084).

The owner's decision of 2026-11-09: deleting an object that has constraints is one
undo step, which restores the object together with every constraint, with the
constraints' own ids. Before #813 the GUI's Delete key and ``delete_object`` each
pushed one ``RemoveConstraintCommand`` per constraint and then the delete. Both now
run the one body ``ui.operations.objects.delete_items``.

Also pinned here: the GUI's bed question ("Delete bed and plants" / "Keep plants" /
Cancel) stays in the view and reaches the operation as its parameter.
"""

from __future__ import annotations

from typing import Any

import pytest
from PyQt6.QtWidgets import QMessageBox

from open_garden_planner.app.application import GardenPlannerApp
from open_garden_planner.core.constraints import AnchorRef
from open_garden_planner.core.measure_snapper import AnchorType
from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.ui.canvas.items import CircleItem, RectangleItem
from tests.operation_calls import call_op


@pytest.fixture
def window(qtbot: Any, monkeypatch: pytest.MonkeyPatch) -> GardenPlannerApp:
    # Mutating a plan dirties it; qtbot's close would block on the unsaved-changes
    # question, so it is answered Discard.
    monkeypatch.setattr(QMessageBox, "question",
                        lambda *_a, **_k: QMessageBox.StandardButton.Discard)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    return win


def _constrained_box(win: GardenPlannerApp) -> tuple[Any, dict[Any, Any]]:
    """A rectangle with three constraints to three peers; returns it and the graph's
    constraints as ``{id: (anchor_a, anchor_b, target)}``."""
    scene = win.canvas_scene
    box = RectangleItem(100, 100, 60, 60, layer_id=scene.active_layer.id)
    scene.addItem(box)
    graph = scene.constraint_graph
    for index in range(3):
        peer = RectangleItem(400 + 200 * index, 100, 40, 40, layer_id=scene.active_layer.id)
        scene.addItem(peer)
        graph.add_constraint(
            AnchorRef(item_id=box.item_id, anchor_type=AnchorType.CENTER),
            AnchorRef(item_id=peer.item_id, anchor_type=AnchorType.CENTER),
            300.0 + 50 * index,
        )
    return box, _constraint_records(win)


def _constraint_records(win: GardenPlannerApp) -> dict[Any, Any]:
    return {
        cid: (c.anchor_a, c.anchor_b, c.target_distance, c.constraint_type)
        for cid, c in win.canvas_scene.constraint_graph.constraints.items()
    }


def _assert_one_step_restores_everything(win: GardenPlannerApp, box: Any,
                                         before: dict[Any, Any], depth: int) -> None:
    manager = win.canvas_view.command_manager
    scene = win.canvas_scene
    assert box.scene() is None
    assert scene.constraint_graph.constraints == {}
    assert manager.undo_depth == depth + 1, "the delete is exactly one undo step"

    manager.undo()
    assert box.scene() is scene
    assert _constraint_records(win) == before, "every constraint is back, with its own id"
    assert manager.undo_depth == depth

    manager.redo()
    assert box.scene() is None
    assert scene.constraint_graph.constraints == {}


def test_the_delete_key_is_one_undo_step_with_three_constraints(window: GardenPlannerApp) -> None:
    box, before = _constrained_box(window)
    assert len(before) == 3
    depth = window.canvas_view.command_manager.undo_depth
    box.setSelected(True)

    window.canvas_view._delete_selected_items()

    _assert_one_step_restores_everything(window, box, before, depth)
    assert window.canvas_view.command_manager.undo_description == "Delete item"


def test_delete_object_is_one_undo_step_with_three_constraints(window: GardenPlannerApp) -> None:
    box, before = _constrained_box(window)
    depth = window.canvas_view.command_manager.undo_depth

    result = call_op(window, "delete_object", item_id=str(box.item_id))

    assert result["constraints_removed"] == 3
    assert result["undo_description"] == "Delete item", "named after the delete, not a constraint"
    _assert_one_step_restores_everything(window, box, before, depth)


def test_delete_object_through_the_dispatcher_is_one_undo_step(window: GardenPlannerApp) -> None:
    """The agent's own path: the provider field and the dispatcher, one hop."""
    box, before = _constrained_box(window)
    depth = window.canvas_view.command_manager.undo_depth
    providers = window._agent_host.build_dispatcher()

    result = providers.call("delete_object", item_id=str(box.item_id))

    assert result["constraints_removed"] == 3
    _assert_one_step_restores_everything(window, box, before, depth)


def _bed_with_plant(win: GardenPlannerApp) -> tuple[Any, Any]:
    scene = win.canvas_scene
    bed = RectangleItem(0, 0, 400, 300, object_type=ObjectType.GARDEN_BED,
                        layer_id=scene.active_layer.id)
    scene.addItem(bed)
    plant = CircleItem(100, 100, 20, object_type=ObjectType.TREE, layer_id=scene.active_layer.id)
    scene.addItem(plant)
    call_op(win, "set_parent_bed", item_id=str(plant.item_id), bed_id=str(bed.item_id))
    assert plant.parent_bed_id == bed.item_id and bed.has_children
    return bed, plant


def _plant_on_a_locked_layer(win: GardenPlannerApp) -> tuple[Any, Any]:
    """A bed holding a plant on a second, LOCKED layer (#1252's refusal path)."""
    bed, plant = _bed_with_plant(win)
    layer_id = call_op(win, "create_layer", name="Locked plants")["layer_id"]
    call_op(win, "set_objects_layer", item_ids=[str(plant.item_id)], layer_id=layer_id)
    call_op(win, "set_layer_property", layer_id=layer_id, locked=True)
    return bed, plant


def _answer(monkeypatch: pytest.MonkeyPatch, label: str | None) -> None:
    """Answer the view's bed question with the button labelled ``label`` (None: Cancel)."""
    monkeypatch.setattr(QMessageBox, "exec", lambda _self: 0)

    def clicked(box: QMessageBox) -> Any:
        if label is None:
            return box.button(QMessageBox.StandardButton.Cancel)
        return next(button for button in box.buttons() if button.text() == label)

    monkeypatch.setattr(QMessageBox, "clickedButton", clicked)


@pytest.mark.parametrize(("label", "plant_goes"), [("Delete bed and plants", True),
                                                   ("Keep plants", False)])
def test_the_bed_question_is_the_operations_parameter(
    window: GardenPlannerApp, monkeypatch: pytest.MonkeyPatch, label: str, plant_goes: bool,
) -> None:
    bed, plant = _bed_with_plant(window)
    manager = window.canvas_view.command_manager
    depth = manager.undo_depth
    _answer(monkeypatch, label)
    bed.setSelected(True)

    window.canvas_view._delete_selected_items()

    assert bed.scene() is None
    assert (plant.scene() is None) is plant_goes
    if not plant_goes:
        assert plant.parent_bed_id is None, "a kept plant is detached"
    assert manager.undo_depth == depth + 1

    manager.undo()
    assert bed.scene() is window.canvas_scene and plant.scene() is window.canvas_scene
    assert plant.parent_bed_id == bed.item_id, "undo re-links the plant"


def test_cancel_deletes_nothing(window: GardenPlannerApp, monkeypatch: pytest.MonkeyPatch) -> None:
    bed, plant = _bed_with_plant(window)
    depth = window.canvas_view.command_manager.undo_depth
    _answer(monkeypatch, None)
    bed.setSelected(True)

    window.canvas_view._delete_selected_items()

    assert bed.scene() is window.canvas_scene and plant.scene() is window.canvas_scene
    assert window.canvas_view.command_manager.undo_depth == depth


def test_delete_object_takes_the_answer_as_a_parameter(window: GardenPlannerApp) -> None:
    """The operation's ``delete_contained_plants`` is the GUI's question; the tool's
    default is "Keep plants"."""
    bed, plant = _bed_with_plant(window)
    manager = window.canvas_view.command_manager
    depth = manager.undo_depth
    window._agent_host.run_operation("delete_object", item_id=str(bed.item_id),
                                     delete_contained_plants=True)
    assert bed.scene() is None and plant.scene() is None
    assert manager.undo_depth == depth + 1, "the delete is exactly ONE undo step"
    manager.undo()
    assert manager.undo_depth == depth
    assert bed.scene() is window.canvas_scene and plant.scene() is window.canvas_scene
    assert plant.parent_bed_id == bed.item_id, "one undo re-links the plant to its bed"
    bed.setSelected(False)

    call_op(window, "delete_object", item_id=str(bed.item_id))
    assert bed.scene() is None and plant.scene() is window.canvas_scene
    assert plant.parent_bed_id is None


def test_delete_object_with_the_plants_refuses_a_locked_contained_plant(
    window: GardenPlannerApp,
) -> None:
    """#1252's refusal path: the flag never deletes what the lock protects.

    The plan, the undo depth and both stacks must be exactly as they were, and the
    refusal must be the delete path's own sentence (not a generic one).
    """
    bed, plant = _plant_on_a_locked_layer(window)
    manager = window.canvas_view.command_manager
    depth = manager.undo_depth
    undo_before = list(manager._undo_stack)
    redo_before = list(manager._redo_stack)

    with pytest.raises(ValueError) as refused:
        call_op(window, "delete_object", item_id=str(bed.item_id),
                delete_contained_plants=True)

    assert "or choose to keep the plants" in str(refused.value)
    assert bed.scene() is window.canvas_scene, "the refused delete removed the bed"
    assert plant.scene() is window.canvas_scene, "the refused delete removed the plant"
    assert plant.parent_bed_id == bed.item_id, "the refused delete broke the link"
    assert manager.undo_depth == depth
    assert list(manager._undo_stack) == undo_before
    assert list(manager._redo_stack) == redo_before

    # And the "keep" answer still works on the same plan: the lock permits detaching.
    call_op(window, "delete_object", item_id=str(bed.item_id))
    assert bed.scene() is None and plant.scene() is window.canvas_scene
    assert plant.parent_bed_id is None
