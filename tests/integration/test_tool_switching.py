"""Integration tests: tool activation and switching.

Verifies that:
  - The default active tool is SELECT.
  - Switching tools works correctly.
  - Switching while a draw is in progress cleanly cancels the draw.
  - Completing a draw auto-switches back to SELECT (add_item behaviour).
  - Escape key cancels an active drawing gesture.
  - Escape always returns to SELECT, from the canvas and from any other widget
    of the main window (manual test of PR #783).
"""


from unittest.mock import MagicMock

import pytest
from PyQt6.QtCore import QPointF, Qt
from PyQt6.QtGui import QKeyEvent, QMouseEvent

from open_garden_planner.core.tools import ToolType
from open_garden_planner.ui.canvas.canvas_view import CanvasView
from open_garden_planner.ui.canvas.items import RectangleItem

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _left_click_event() -> MagicMock:
    event = MagicMock(spec=QMouseEvent)
    event.button.return_value = Qt.MouseButton.LeftButton
    event.modifiers.return_value = Qt.KeyboardModifier.NoModifier
    return event


def _escape_key_event() -> MagicMock:
    event = MagicMock(spec=QKeyEvent)
    event.key.return_value = Qt.Key.Key_Escape
    event.modifiers.return_value = Qt.KeyboardModifier.NoModifier
    return event


def _rect_count(view: CanvasView) -> int:
    return sum(1 for i in view.scene().items() if isinstance(i, RectangleItem))


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


class TestToolSwitching:
    """Tool activation and switching integration tests."""

    def test_default_tool_is_select(self, canvas: CanvasView, qtbot: object) -> None:
        """After CanvasView initialisation the SELECT tool is active."""
        assert canvas.tool_manager.active_tool_type == ToolType.SELECT

    def test_switch_to_rectangle(self, canvas: CanvasView, qtbot: object) -> None:
        """set_active_tool(RECTANGLE) makes RECTANGLE the active tool."""
        canvas.set_active_tool(ToolType.RECTANGLE)
        assert canvas.tool_manager.active_tool_type == ToolType.RECTANGLE

    def test_switch_to_circle(self, canvas: CanvasView, qtbot: object) -> None:
        """set_active_tool(CIRCLE) makes CIRCLE the active tool."""
        canvas.set_active_tool(ToolType.CIRCLE)
        assert canvas.tool_manager.active_tool_type == ToolType.CIRCLE

    def test_switch_to_polygon(self, canvas: CanvasView, qtbot: object) -> None:
        """set_active_tool(POLYGON) makes POLYGON the active tool."""
        canvas.set_active_tool(ToolType.POLYGON)
        assert canvas.tool_manager.active_tool_type == ToolType.POLYGON

    def test_switch_from_select_to_rectangle_and_back(self, canvas: CanvasView, qtbot: object) -> None:
        """Switching between tools updates active_tool_type each time."""
        assert canvas.tool_manager.active_tool_type == ToolType.SELECT
        canvas.set_active_tool(ToolType.RECTANGLE)
        assert canvas.tool_manager.active_tool_type == ToolType.RECTANGLE
        canvas.set_active_tool(ToolType.SELECT)
        assert canvas.tool_manager.active_tool_type == ToolType.SELECT

    def test_tool_changed_signal_emitted(self, canvas: CanvasView, qtbot: object) -> None:
        """tool_manager.tool_changed is emitted when switching tools."""
        with qtbot.waitSignal(canvas.tool_manager.tool_changed, timeout=500):
            canvas.set_active_tool(ToolType.RECTANGLE)

    def test_switch_while_drawing_cancels_draw(self, canvas: CanvasView, qtbot: object) -> None:
        """Switching away from a tool mid-draw cancels the ongoing gesture.

        BaseTool.deactivate() calls self.cancel() — so no partial item should remain
        and the old tool's drawing state should be reset.
        """
        event = _left_click_event()
        canvas.set_active_tool(ToolType.RECTANGLE)
        tool = canvas.tool_manager.active_tool

        # Start a draw gesture but don't release
        tool.mouse_press(event, QPointF(100, 100))
        assert tool._is_drawing is True

        # Switch tool — deactivate() calls cancel()
        canvas.set_active_tool(ToolType.SELECT)

        # Previous tool state should be reset
        assert tool._is_drawing is False
        assert tool._preview_item is None
        # No item should have been created
        assert _rect_count(canvas) == 0

    def test_draw_tool_stays_active_after_completing_draw(self, canvas: CanvasView, qtbot: object) -> None:
        """After completing a draw gesture the tool remains active (not auto-switched).

        CanvasView.add_item() does NOT switch to SELECT for tool-based draws.
        (SELECT auto-switch only happens for gallery drag-drop, not tool gestures.)
        The user must press Escape or select SELECT explicitly.
        """
        event = _left_click_event()
        canvas.set_active_tool(ToolType.RECTANGLE)
        tool = canvas.tool_manager.active_tool

        tool.mouse_press(event, QPointF(100, 100))
        tool.mouse_move(event, QPointF(400, 300))
        tool.mouse_release(event, QPointF(400, 300))

        # Tool stays as RECTANGLE — draw again immediately is possible
        assert canvas.tool_manager.active_tool_type == ToolType.RECTANGLE

    def test_escape_cancels_active_draw_gesture(self, canvas: CanvasView, qtbot: object) -> None:
        """Escape key during a draw cancels the gesture (no item created)."""
        click = _left_click_event()
        canvas.set_active_tool(ToolType.RECTANGLE)
        tool = canvas.tool_manager.active_tool

        tool.mouse_press(click, QPointF(100, 100))
        assert tool._is_drawing is True

        # Simulate Escape via the tool's key_press handler
        esc = _escape_key_event()
        tool.key_press(esc)

        assert tool._is_drawing is False
        assert _rect_count(canvas) == 0


class TestEscapeReturnsToSelect:
    """Esc ends every tool; V was the only key that did (manual test, PR #783)."""

    def test_escape_on_the_canvas_returns_every_tool_to_select(
        self, canvas: CanvasView, qtbot: object
    ) -> None:
        from PyQt6.QtTest import QTest

        stuck = []
        for tool_type in list(canvas.tool_manager._tools):
            canvas.set_active_tool(tool_type)
            assert canvas.tool_manager.active_tool_type == tool_type
            QTest.keyClick(canvas, Qt.Key.Key_Escape)
            if canvas.tool_manager.active_tool_type != ToolType.SELECT:
                stuck.append(tool_type.name)
        assert stuck == []

    def test_escape_mid_gesture_cancels_the_draw_and_returns_to_select(
        self, canvas: CanvasView, qtbot: object
    ) -> None:
        from PyQt6.QtTest import QTest

        from open_garden_planner.ui.canvas.items import PolygonItem

        canvas.set_active_tool(ToolType.POLYGON)
        tool = canvas.tool_manager.active_tool
        items_before = len(canvas.scene().items())
        for point in (QPointF(100, 100), QPointF(300, 100), QPointF(300, 300)):
            tool.mouse_press(_left_click_event(), point)
        assert len(canvas.scene().items()) > items_before, "no preview was drawn"

        QTest.keyClick(canvas, Qt.Key.Key_Escape)

        assert canvas.tool_manager.active_tool_type == ToolType.SELECT
        assert len(canvas.scene().items()) == items_before, "a preview survived Esc"
        assert not any(isinstance(i, PolygonItem) for i in canvas.scene().items())

    def test_escape_takes_the_distance_angle_prompt_away(
        self, canvas: CanvasView, qtbot: object
    ) -> None:
        """The prompt follows the mouse; Esc with the mouse at rest must hide it."""
        from PyQt6.QtCore import QPoint
        from PyQt6.QtTest import QTest

        canvas.resize(800, 600)
        canvas.show()
        QTest.qWaitForWindowExposed(canvas)
        canvas.set_dynamic_input_enabled(True)
        canvas.set_active_tool(ToolType.POLYGON)
        viewport = canvas.viewport()
        QTest.mouseClick(viewport, Qt.MouseButton.LeftButton, pos=QPoint(300, 300))
        QTest.mouseMove(viewport, QPoint(380, 340))
        QTest.qWait(20)
        overlay = canvas._dynamic_overlay
        assert overlay is not None and overlay.isVisible(), "no prompt to hide"

        QTest.keyClick(canvas, Qt.Key.Key_Escape)

        assert canvas.tool_manager.active_tool_type == ToolType.SELECT
        assert not overlay.isVisible()

    def test_one_escape_finishes_a_text_annotation_and_returns_to_select(
        self, canvas: CanvasView, qtbot: object
    ) -> None:
        """The focused inline editor gets Esc first, then the tool ends.

        The view sees keys before the scene: without the forwarding the tool
        switch swallowed the key and the edit needed a second Esc.
        """
        from PyQt6.QtCore import QPoint
        from PyQt6.QtTest import QTest

        from open_garden_planner.ui.canvas.items.text_item import TextItem

        canvas.resize(800, 600)
        canvas.show()
        QTest.qWaitForWindowExposed(canvas)
        canvas.set_active_tool(ToolType.TEXT)
        QTest.mouseClick(canvas.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(300, 300))
        item = next(i for i in canvas.scene().items() if isinstance(i, TextItem))
        assert item._editing and canvas.scene().focusItem() is item
        item.setPlainText("abc")

        QTest.keyClick(canvas, Qt.Key.Key_Escape)

        assert canvas.tool_manager.active_tool_type == ToolType.SELECT
        assert item._editing is False, "the edit needed a second Esc"
        assert item.scene() is canvas.scene()
        assert item.content == "abc"

    def test_escaping_an_empty_text_annotation_leaves_no_ghost_undo_entry(
        self, canvas: CanvasView, qtbot: object
    ) -> None:
        """#827: the empty item and its CreateItemCommand leave together.

        Before the fix Esc removed only the scene item: the executed
        ``CreateItemCommand`` stayed on the stack, so undo swallowed a dead
        entry and redo resurrected the ghost annotation (which could then be
        serialized). The rectangle proves the real history survives intact.
        """
        from PyQt6.QtCore import QCoreApplication, QPoint
        from PyQt6.QtTest import QTest

        from open_garden_planner.ui.canvas.items.text_item import TextItem

        canvas.resize(800, 600)
        canvas.show()
        QTest.qWaitForWindowExposed(canvas)

        # Baseline: one real rectangle committed through the normal draw path.
        draw = _left_click_event()
        canvas.set_active_tool(ToolType.RECTANGLE)
        rect_tool = canvas.tool_manager.active_tool
        rect_tool.mouse_press(draw, QPointF(50, 50))
        rect_tool.mouse_move(draw, QPointF(250, 150))
        rect_tool.mouse_release(draw, QPointF(250, 150))
        manager = canvas.command_manager
        depth_before = manager.undo_depth
        assert depth_before == 1
        assert _rect_count(canvas) == 1

        # The placement click registers its creation command...
        canvas.set_active_tool(ToolType.TEXT)
        QTest.mouseClick(canvas.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(500, 400))
        assert any(isinstance(i, TextItem) for i in canvas.scene().items())
        assert manager.undo_depth == depth_before + 1

        # ...and Esc takes both the item and the command away again.
        QTest.keyClick(canvas, Qt.Key.Key_Escape)

        assert canvas.tool_manager.active_tool_type == ToolType.SELECT
        assert not any(isinstance(i, TextItem) for i in canvas.scene().items())
        assert manager.undo_depth == depth_before
        assert manager.undo_description == QCoreApplication.translate(
            "Commands", "Create {item_type}"
        ).format(item_type="rectangle")

        # The baseline rectangle still round-trips; the ghost never returns.
        manager.undo()
        assert _rect_count(canvas) == 0
        manager.redo()
        assert _rect_count(canvas) == 1
        assert not any(isinstance(i, TextItem) for i in canvas.scene().items())
        assert manager.undo_depth == depth_before

    def test_escaping_an_empty_text_annotation_leaves_the_plan_revision_alone(
        self, canvas: CanvasView, qtbot: object
    ) -> None:
        """#909: a net-zero gesture must not announce a plan change."""
        from PyQt6.QtCore import QPoint
        from PyQt6.QtTest import QTest

        from open_garden_planner.ui.canvas.items.text_item import TextItem

        canvas.resize(800, 600)
        canvas.show()
        QTest.qWaitForWindowExposed(canvas)
        revision_before = canvas.scene().plan_revision

        canvas.set_active_tool(ToolType.TEXT)
        QTest.mouseClick(canvas.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(300, 300))
        assert any(isinstance(i, TextItem) for i in canvas.scene().items())
        assert canvas.scene().plan_revision == revision_before, (
            "the pending placement is held: it is not a plan change until committed"
        )

        QTest.keyClick(canvas, Qt.Key.Key_Escape)

        assert not any(isinstance(i, TextItem) for i in canvas.scene().items())
        assert canvas.scene().plan_revision == revision_before

    def test_a_committed_text_annotation_announces_one_plan_change(
        self, canvas: CanvasView, qtbot: object
    ) -> None:
        """The held gesture releases as exactly one revision when it commits."""
        from PyQt6.QtCore import QPoint
        from PyQt6.QtTest import QTest

        from open_garden_planner.ui.canvas.items.text_item import TextItem

        canvas.resize(800, 600)
        canvas.show()
        QTest.qWaitForWindowExposed(canvas)
        revision_before = canvas.scene().plan_revision
        changes: list[int] = []
        canvas.scene().plan_changed.connect(changes.append)

        canvas.set_active_tool(ToolType.TEXT)
        QTest.mouseClick(canvas.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(300, 300))
        item = next(i for i in canvas.scene().items() if isinstance(i, TextItem))
        item.setPlainText("Garden Bed #1")
        QTest.keyClick(canvas, Qt.Key.Key_Escape)

        assert canvas.scene().plan_revision == revision_before + 1
        assert changes == [revision_before + 1]

    def test_a_document_replacement_drops_a_pending_annotations_hold(
        self, canvas: CanvasView, qtbot: object
    ) -> None:
        """Loading another plan mid-annotation must not silence its plan changes (#909)."""
        from PyQt6.QtCore import QPoint
        from PyQt6.QtTest import QTest

        canvas.resize(800, 600)
        canvas.show()
        QTest.qWaitForWindowExposed(canvas)

        canvas.set_active_tool(ToolType.TEXT)
        QTest.mouseClick(canvas.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(300, 300))

        # A load replaces the document under the pending annotation.
        canvas.scene().clear()
        revision = canvas.scene().plan_revision
        canvas.scene().note_plan_changed()
        assert canvas.scene().plan_revision == revision + 1, (
            "the replacement document's changes were still held"
        )

        # The stale Escape must not raise and must let go of the dead item.
        QTest.keyClick(canvas, Qt.Key.Key_Escape)
        assert canvas.tool_manager.active_tool_type == ToolType.SELECT

    def test_non_empty_text_annotation_escape_preserves_undo_history(
        self, canvas: CanvasView, qtbot: object
    ) -> None:
        """Non-empty text annotation remains in scene and can be undone/redone."""
        from PyQt6.QtCore import QCoreApplication, QPoint
        from PyQt6.QtTest import QTest

        from open_garden_planner.ui.canvas.items.text_item import TextItem

        canvas.resize(800, 600)
        canvas.show()
        QTest.qWaitForWindowExposed(canvas)

        manager = canvas.command_manager
        depth_before = manager.undo_depth

        canvas.set_active_tool(ToolType.TEXT)
        QTest.mouseClick(canvas.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(300, 300))
        item = next(i for i in canvas.scene().items() if isinstance(i, TextItem))
        item.setPlainText("Garden Bed #1")

        QTest.keyClick(canvas, Qt.Key.Key_Escape)

        assert canvas.tool_manager.active_tool_type == ToolType.SELECT
        assert item.scene() is canvas.scene()
        assert item.content == "Garden Bed #1"
        assert manager.undo_depth == depth_before + 1
        assert manager.undo_description == QCoreApplication.translate(
            "Commands", "Create {item_type}"
        ).format(item_type="text")

        manager.undo()
        assert item.scene() is None
        assert manager.undo_depth == depth_before

        manager.redo()
        assert item.scene() is canvas.scene()
        assert manager.undo_depth == depth_before + 1

    def test_repeated_escape_on_empty_text_annotation_is_idempotent(
        self, canvas: CanvasView, qtbot: object
    ) -> None:
        """Pressing Escape repeatedly does not raise or corrupt history."""
        from PyQt6.QtCore import QPoint
        from PyQt6.QtTest import QTest

        from open_garden_planner.ui.canvas.items.text_item import TextItem

        canvas.resize(800, 600)
        canvas.show()
        QTest.qWaitForWindowExposed(canvas)

        manager = canvas.command_manager
        depth_before = manager.undo_depth

        canvas.set_active_tool(ToolType.TEXT)
        QTest.mouseClick(canvas.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(300, 300))
        assert any(isinstance(i, TextItem) for i in canvas.scene().items())
        assert manager.undo_depth == depth_before + 1

        # First escape removes empty item and discards command
        QTest.keyClick(canvas, Qt.Key.Key_Escape)
        assert canvas.tool_manager.active_tool_type == ToolType.SELECT
        assert not any(isinstance(i, TextItem) for i in canvas.scene().items())
        assert manager.undo_depth == depth_before

        # Subsequent escapes must not crash or mutate history
        QTest.keyClick(canvas, Qt.Key.Key_Escape)
        QTest.keyClick(canvas, Qt.Key.Key_Escape)
        assert manager.undo_depth == depth_before
        assert not manager.can_redo

    def test_clicking_away_with_no_text_leaves_no_empty_annotation(
        self, canvas: CanvasView, qtbot: object
    ) -> None:
        """A second click finishes the first annotation (#827).

        Clicking elsewhere is the documented way to finish an annotation, so
        an empty first annotation must leave neither a scene item nor a stack
        entry — otherwise "click away" silently plants a blank note that is
        then saved with the plan. Identity, not just the count, is asserted:
        a regression that finishes the first note without starting the second
        would pass a count-only check.
        """
        from PyQt6.QtCore import QPoint
        from PyQt6.QtTest import QTest

        from open_garden_planner.ui.canvas.items.text_item import TextItem

        canvas.resize(800, 600)
        canvas.show()
        QTest.qWaitForWindowExposed(canvas)

        manager = canvas.command_manager
        depth_before = manager.undo_depth

        canvas.set_active_tool(ToolType.TEXT)
        QTest.mouseClick(canvas.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(300, 300))
        first = next(i for i in canvas.scene().items() if isinstance(i, TextItem))
        assert manager.undo_depth == depth_before + 1

        # The second click finishes the empty first annotation and starts another.
        QTest.mouseClick(canvas.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(500, 400))
        items = [i for i in canvas.scene().items() if isinstance(i, TextItem)]
        assert len(items) == 1, "the empty first annotation must not survive the click"
        survivor = items[0]
        assert survivor is not first
        assert first.scene() is None
        assert survivor.toPlainText() == ""
        assert canvas.scene().focusItem() is survivor, "the new note is the one being edited"
        assert manager.undo_depth == depth_before + 1

        QTest.keyClick(canvas, Qt.Key.Key_Escape)
        assert not any(isinstance(i, TextItem) for i in canvas.scene().items())
        assert manager.undo_depth == depth_before

    def test_clicking_away_with_text_keeps_the_note_and_its_text(
        self, canvas: CanvasView, qtbot: object
    ) -> None:
        """A non-empty note is committed by the click, not lost (#827).

        The placement can end without a focus-out (a tool switch, a click that
        starts the next annotation), and ``TextItem.content`` is what the plan
        serializes. The click path must therefore commit the note itself, or
        the text is on screen and empty in the saved file.
        """
        from PyQt6.QtCore import QPoint
        from PyQt6.QtTest import QTest

        from open_garden_planner.ui.canvas.items.text_item import TextItem

        canvas.resize(800, 600)
        canvas.show()
        QTest.qWaitForWindowExposed(canvas)

        manager = canvas.command_manager
        depth_before = manager.undo_depth

        canvas.set_active_tool(ToolType.TEXT)
        QTest.mouseClick(canvas.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(300, 300))
        first = next(i for i in canvas.scene().items() if isinstance(i, TextItem))
        first.setPlainText("Garden Bed #1")

        QTest.mouseClick(canvas.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(500, 400))

        assert first.scene() is canvas.scene()
        assert first.content == "Garden Bed #1", "the click must commit the note"
        assert first._editing is False
        assert manager.undo_depth == depth_before + 2

        QTest.keyClick(canvas, Qt.Key.Key_Escape)
        notes = [i for i in canvas.scene().items() if isinstance(i, TextItem)]
        assert notes == [first], "only the empty second note leaves; the real one stays"
        assert manager.undo_depth == depth_before + 1

    def test_cancellation_with_interleaved_command_preserves_consistency(
        self, canvas: CanvasView, qtbot: object
    ) -> None:
        """Interleaved command prevents discard; scene item and command stay together."""
        from PyQt6.QtCore import QPoint
        from PyQt6.QtTest import QTest

        from open_garden_planner.core.commands import CreateItemCommand
        from open_garden_planner.ui.canvas.items.rectangle_item import RectangleItem
        from open_garden_planner.ui.canvas.items.text_item import TextItem

        canvas.resize(800, 600)
        canvas.show()
        QTest.qWaitForWindowExposed(canvas)

        manager = canvas.command_manager
        depth_before = manager.undo_depth

        # Place pending text annotation
        canvas.set_active_tool(ToolType.TEXT)
        text_tool = canvas.tool_manager.active_tool
        QTest.mouseClick(canvas.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(300, 300))
        text_item = next(i for i in canvas.scene().items() if isinstance(i, TextItem))
        assert manager.undo_depth == depth_before + 1

        # Interleave another command onto the stack
        other_item = RectangleItem(10, 10, 50, 50)
        other_cmd = CreateItemCommand(canvas.scene(), other_item, "rectangle")
        manager.execute(other_cmd)
        assert manager.undo_depth == depth_before + 2

        # Cancellation must fail discard and keep text item in scene
        assert text_tool is not None
        text_tool.cancel()

        assert text_item.scene() is canvas.scene(), "empty item must remain if discard fails"
        assert other_item.scene() is canvas.scene()
        assert manager.undo_depth == depth_before + 2

        # Undoing in sequence works cleanly
        manager.undo()  # undos rectangle
        assert other_item.scene() is None
        assert text_item.scene() is canvas.scene()

        manager.undo()  # undos text annotation
        assert text_item.scene() is None

        manager.redo()  # restores text annotation
        assert text_item.scene() is canvas.scene()

        manager.redo()  # restores rectangle
        assert other_item.scene() is canvas.scene()

    def test_click_path_refuses_a_buried_command_and_keeps_the_pair(
        self, canvas: CanvasView, qtbot: object
    ) -> None:
        """The refusal branch also holds through the click that finishes a note.

        If another command was pushed after the placement, the finishing click
        cannot discard the empty note's command: the click *asks* discard (the
        spy proves the new caller is wired), is refused, the note stays with
        its command, and the click starts a second note.
        """
        from unittest.mock import patch

        from PyQt6.QtCore import QPoint
        from PyQt6.QtTest import QTest

        from open_garden_planner.core.commands import CreateItemCommand
        from open_garden_planner.ui.canvas.items.rectangle_item import RectangleItem
        from open_garden_planner.ui.canvas.items.text_item import TextItem

        canvas.resize(800, 600)
        canvas.show()
        QTest.qWaitForWindowExposed(canvas)

        manager = canvas.command_manager
        depth_before = manager.undo_depth

        canvas.set_active_tool(ToolType.TEXT)
        QTest.mouseClick(canvas.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(300, 300))
        first = next(i for i in canvas.scene().items() if isinstance(i, TextItem))
        first_command = manager.peek_undo()
        assert manager.undo_depth == depth_before + 1

        # Bury the placement's command, then finish the empty note with a click.
        other_item = RectangleItem(10, 10, 50, 50)
        manager.execute(CreateItemCommand(canvas.scene(), other_item, "rectangle"))
        assert manager.undo_depth == depth_before + 2

        calls: list[tuple[object, bool]] = []
        real_discard = manager.discard

        def recording(command):
            result = real_discard(command)
            calls.append((command, result))
            return result

        with patch.object(manager, "discard", side_effect=recording) as spy:
            QTest.mouseClick(canvas.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(500, 400))

        assert spy.call_count == 1, "the click path must ask discard"
        assert calls == [(first_command, False)], "a buried command is refused"

        notes = [i for i in canvas.scene().items() if isinstance(i, TextItem)]
        assert len(notes) == 2
        assert first.scene() is canvas.scene(), "a refused discard keeps the pair"
        assert manager.undo_depth == depth_before + 3

        # History first flushes (and withdraws) the second empty editor, then
        # undoes the interleaved rectangle. The refused first pair stays intact.
        manager.undo()
        assert other_item.scene() is None
        assert first.scene() is canvas.scene()
        manager.undo()  # the first note
        assert first.scene() is None

    def test_a_label_editor_under_a_drawing_tool_closes_on_the_first_escape(
        self, canvas: CanvasView, qtbot: object
    ) -> None:
        from PyQt6.QtTest import QTest

        canvas.resize(800, 600)
        canvas.show()
        QTest.qWaitForWindowExposed(canvas)
        bed = RectangleItem(100, 100, 300, 200)
        bed.name = "Bed"
        canvas.scene().addItem(bed)
        canvas.set_active_tool(ToolType.RECTANGLE)
        bed.start_label_edit()
        editor = bed._edit_label_item
        assert editor is not None and editor.isVisible()
        # The editor takes the focus on the next event-loop turn.
        qtbot.waitUntil(  # type: ignore[attr-defined]
            lambda: canvas.scene().focusItem() is editor, timeout=2000
        )

        QTest.keyClick(canvas, Qt.Key.Key_Escape)

        assert not editor.isVisible(), "the label editor needed a second Esc"
        assert bed.name == "Bed"
        assert canvas.tool_manager.active_tool_type == ToolType.SELECT

    def test_one_escape_finishes_a_callout_and_returns_to_select(
        self, canvas: CanvasView, qtbot: object
    ) -> None:
        """The Callout tool stays active while its text is edited."""
        from PyQt6.QtCore import QPoint
        from PyQt6.QtTest import QTest

        from open_garden_planner.ui.canvas.items.callout_item import CalloutItem

        canvas.resize(800, 600)
        canvas.show()
        QTest.qWaitForWindowExposed(canvas)
        canvas.set_active_tool(ToolType.CALLOUT)
        viewport = canvas.viewport()
        QTest.mouseClick(viewport, Qt.MouseButton.LeftButton, pos=QPoint(300, 300))
        QTest.mouseClick(viewport, Qt.MouseButton.LeftButton, pos=QPoint(420, 240))
        callout = next(i for i in canvas.scene().items() if isinstance(i, CalloutItem))
        editor = canvas.scene().focusItem()
        assert editor is not None and hasattr(editor, "toPlainText")
        assert canvas.tool_manager.active_tool_type == ToolType.CALLOUT
        editor.setPlainText("note")

        QTest.keyClick(canvas, Qt.Key.Key_Escape)

        assert canvas.tool_manager.active_tool_type == ToolType.SELECT
        assert canvas.scene().focusItem() is not editor, "the edit needed a second Esc"
        assert callout.scene() is canvas.scene()
        assert callout.to_dict()["content"] == "note"

    def test_the_shortcuts_dialog_lists_escape(self, qtbot: object) -> None:
        from PyQt6.QtWidgets import QLabel

        from open_garden_planner.ui.dialogs.shortcuts_dialog import ShortcutsDialog

        dialog = ShortcutsDialog()
        qtbot.addWidget(dialog)  # type: ignore[attr-defined]
        labels = {label.text() for label in dialog.findChildren(QLabel)}
        assert "Cancel and return to the Select tool" in labels

    def test_escape_with_select_active_changes_nothing(
        self, canvas: CanvasView, qtbot: object
    ) -> None:
        assert canvas.return_to_select_tool() is False
        assert canvas.tool_manager.active_tool_type == ToolType.SELECT

    def test_escape_anywhere_in_the_running_window_returns_to_select(
        self, qtbot: object, monkeypatch: object
    ) -> None:
        """Right after a tool was picked, the focus is rarely on the canvas."""
        from PyQt6.QtTest import QTest
        from PyQt6.QtWidgets import QMessageBox

        from open_garden_planner.app.application import GardenPlannerApp

        monkeypatch.setattr(  # type: ignore[attr-defined]
            QMessageBox,
            "question",
            lambda *_args, **_kwargs: QMessageBox.StandardButton.Discard,
        )
        window = GardenPlannerApp()
        qtbot.addWidget(window)  # type: ignore[attr-defined]
        window.show()
        QTest.qWaitForWindowExposed(window)
        view = window.canvas_view
        focus_holders = {
            "the canvas": view,
            "the properties panel": window.properties_panel,
            "the object search field": window.category_toolbar._search_field,
            "the window's own focus widget": window.focusWidget() or window,
            "the main window": window,
        }
        stuck = []
        for tool_type in (
            ToolType.RAISED_BED,
            ToolType.HOUSE,
            ToolType.TREE,
            ToolType.POLYGON,
            ToolType.MEASURE,
            ToolType.CONSTRAINT,
            ToolType.SPLIT,
            ToolType.TEXT,
        ):
            for name, widget in focus_holders.items():
                window._on_tool_selected(tool_type)
                assert view.tool_manager.active_tool_type == tool_type
                QTest.keyClick(widget, Qt.Key.Key_Escape)
                if view.tool_manager.active_tool_type != ToolType.SELECT:
                    stuck.append(f"{tool_type.name} with Esc in {name}")
        assert stuck == []
        assert window.main_toolbar._buttons[ToolType.SELECT].isChecked()

        # The Select button itself always worked; keep it that way.
        window._on_tool_selected(ToolType.RAISED_BED)
        QTest.mouseClick(
            window.main_toolbar._buttons[ToolType.SELECT], Qt.MouseButton.LeftButton
        )
        assert view.tool_manager.active_tool_type == ToolType.SELECT

    def test_a_cancelled_empty_annotation_leaves_a_clean_project_clean(
        self, qtbot: object
    ) -> None:
        """#909: click + Esc must not ask to save a plan that did not change."""
        from PyQt6.QtCore import QPoint
        from PyQt6.QtTest import QTest

        from open_garden_planner.app.application import GardenPlannerApp
        from open_garden_planner.ui.canvas.items.text_item import TextItem

        window = GardenPlannerApp()
        qtbot.addWidget(window)  # type: ignore[attr-defined]
        window.resize(900, 700)
        window.show()
        QTest.qWaitForWindowExposed(window)

        project = window._project_manager
        scene = window.canvas_scene
        view = window.canvas_view
        project.mark_clean()
        revision_before = scene.plan_revision
        depth_before = view.command_manager.undo_depth

        view.set_active_tool(ToolType.TEXT)
        QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(400, 300))
        assert any(isinstance(i, TextItem) for i in scene.items())
        # While the note may still be kept, the placement IS an unsaved change.
        assert project.is_dirty is True

        QTest.keyClick(view, Qt.Key.Key_Escape)

        assert not any(isinstance(i, TextItem) for i in scene.items())
        assert view.command_manager.undo_depth == depth_before
        assert scene.plan_revision == revision_before
        assert project.is_dirty is False, "a net-zero gesture dirtied a clean plan"

    def test_a_direct_project_change_during_a_pending_annotation_survives_esc(
        self, qtbot: object
    ) -> None:
        """#909: the dirty restore must not hide a non-command project edit.

        ``ProjectManager.set_location`` and its siblings call ``mark_dirty``
        directly, not through the undo stack. One such edit while an empty note
        is pending must keep the project dirty after Esc.
        """
        from PyQt6.QtCore import QPoint
        from PyQt6.QtTest import QTest

        from open_garden_planner.app.application import GardenPlannerApp
        from open_garden_planner.ui.canvas.items.text_item import TextItem

        window = GardenPlannerApp()
        qtbot.addWidget(window)  # type: ignore[attr-defined]
        window.resize(900, 700)
        window.show()
        QTest.qWaitForWindowExposed(window)

        project = window._project_manager
        scene = window.canvas_scene
        view = window.canvas_view
        project.mark_clean()

        view.set_active_tool(ToolType.TEXT)
        QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(400, 300))
        assert any(isinstance(i, TextItem) for i in scene.items())

        location = {"latitude": 52.5, "longitude": 13.4}
        project.set_location(location)

        QTest.keyClick(view, Qt.Key.Key_Escape)

        assert not any(isinstance(i, TextItem) for i in scene.items())
        assert project.is_dirty is True, "a real direct edit was cleared with the note"
        assert project.location == location

        # pytest-qt closes the window at teardown; leave it clean for that path.
        project.mark_clean()


class TestToolSwitchesGoThroughTheView:
    """#829: every switch uses ``CanvasView.set_active_tool``.

    ``_tool_manager.set_active_tool`` skips the view's cleanup (the typed-input
    buffer and the distance/angle prompt), so a context-menu action that took
    it directly left both over the Select tool.
    """

    def test_switching_clears_a_pending_typed_coordinate(
        self, canvas: CanvasView, qtbot: object
    ) -> None:
        canvas._input_buffer.set_text("@500,0")
        assert canvas._input_buffer.text == "@500,0"

        canvas.set_active_tool(ToolType.SELECT)

        assert canvas._input_buffer.text == ""

    @pytest.mark.guard
    def test_nothing_outside_the_view_reaches_the_tool_manager(self) -> None:
        """A drift guard: the four context-menu/offset sites now use the view."""
        from pathlib import Path

        root = Path(__file__).resolve().parents[2] / "src" / "open_garden_planner"
        offenders = []
        for path in root.rglob("*.py"):
            if path.name == "canvas_view.py":
                continue
            text = path.read_text(encoding="utf-8")
            if "._tool_manager.set_active_tool(" in text:
                offenders.append(str(path.relative_to(root)))
        assert offenders == []
