"""History operations (#813): undo, redo and the stack read, on the GUI's ONE stack.

``undo`` and ``redo`` move the plan's global LIFO stack, the same one Edit > Undo
moves; they push no step of their own, so they are declared not undoable.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from open_garden_planner.core.agent.history import history_from_command_manager
from open_garden_planner.core.operations import operation

if TYPE_CHECKING:
    from open_garden_planner.ui.operations.context import OpContext

#: Why undo and redo push no step of their own.
HISTORY_REASON = "It moves the plan's undo stack itself; the opposite call reverses it."


@operation(domain="history", effect="plan_write", gate="write_token",
           undo="not_undoable", reason=HISTORY_REASON)
def undo(ctx: OpContext) -> dict[str, Any]:
    """Main-thread body of the authenticated MCP ``undo`` tool."""
    manager = ctx.command_manager
    if not manager.can_undo:
        raise ValueError("Nothing to undo.")
    description = manager.undo_english_description or "Unknown command"
    manager.undo()
    return {
        "action": "undo",
        "command_description": description,
        "can_undo": manager.can_undo,
        "can_redo": manager.can_redo,
    }


@operation(domain="history", effect="plan_write", gate="write_token",
           undo="not_undoable", reason=HISTORY_REASON)
def redo(ctx: OpContext) -> dict[str, Any]:
    """Main-thread body of the authenticated MCP ``redo`` tool."""
    manager = ctx.command_manager
    if not manager.can_redo:
        raise ValueError("Nothing to redo.")
    description = manager.redo_english_description or "Unknown command"
    manager.redo()
    return {
        "action": "redo",
        "command_description": description,
        "can_undo": manager.can_undo,
        "can_redo": manager.can_redo,
    }


@operation(domain="history", effect="read", gate="open")
def get_history(ctx: OpContext) -> dict[str, Any]:
    """Read the undo/redo stack state (US-D2.7, read-only)."""
    return history_from_command_manager(ctx.command_manager).model_dump()
