"""Integration tests for agent delete_object on a group containing journal pins (issue #740)."""

from open_garden_planner.core.commands import AddJournalNoteCommand, GroupCommand
from open_garden_planner.core.project import ProjectManager
from open_garden_planner.models.journal_note import JournalNote
from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
from open_garden_planner.ui.canvas.canvas_view import CanvasView
from open_garden_planner.ui.canvas.items.journal_pin_item import JournalPinItem
from open_garden_planner.ui.canvas.items.rectangle_item import RectangleItem
from tests.op_context import standalone_context
from tests.operation_calls import call_op


def test_agent_delete_object_on_group_prunes_nested_notes(qtbot: object) -> None:
    """Agent delete_object(group_id) removes nested pins and notes in one undo step."""
    scene = CanvasScene()
    view = CanvasView(scene=scene)
    pm = ProjectManager()
    # The operation context the app would give the agent, over this scene, project
    # and undo stack (no app needed).
    ctx = standalone_context(scene=scene, project_manager=pm,
                             command_manager=view.command_manager)

    note = JournalNote(date="2026-05-13", text="Planting note", scene_x=10.0, scene_y=20.0)
    pin = JournalPinItem(x=10.0, y=20.0, note_id=note.id)
    rect = RectangleItem(0.0, 0.0, 100.0, 100.0, layer_id=scene.active_layer.id)
    scene.addItem(rect)
    view.command_manager.execute(AddJournalNoteCommand(pm, scene, pin, note))
    assert note.id in pm.garden_journal_notes

    # Group rect and pin
    cmd = GroupCommand(scene, [rect, pin])
    view.command_manager.execute(cmd)
    group = rect.parentItem()
    assert group is not None
    group_id_str = str(group.item_id)

    # Agent calls delete_object on the group
    result = call_op(ctx, "delete_object", item_id=group_id_str)
    assert result["action"] == "delete"
    assert group.scene() is None
    assert pin.scene() is None
    assert note.id not in pm.garden_journal_notes

    # Undo restores group, pin, and note in ONE step
    call_op(ctx, "undo")
    assert group.scene() is scene
    assert pin.parentItem() is group
    assert note.id in pm.garden_journal_notes

    # Redo deletes group, pin, and note again
    view.command_manager.redo()
    assert group.scene() is None
    assert note.id not in pm.garden_journal_notes
