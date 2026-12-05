"""Agent API tools: the undo history (``get_history``, ``undo``, ``redo``).

The stack is the GUI's own global LIFO history (``CommandManager``): an agent's undo
may reverse a human edit and the other way round.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import anyio

from open_garden_planner.core.agent.schema import HistoryResult, HistoryState

if TYPE_CHECKING:
    from open_garden_planner.agent_api.providers import OperationDispatcher
    from open_garden_planner.agent_api.registry import Registrar


def register(r: Registrar, providers: OperationDispatcher) -> None:
    """Register the history tools on ``r``."""

    @r.tool(effect="read", gate="open", toolset="core")
    async def get_history() -> HistoryState:
        """Report the current undo/redo stack state (US-D2.7, read-only).

        Lets an agent assert the D2 undo contract — "one call = one undo step"
        and "refusals leave the stack untouched" — without reading the GUI's
        Edit menu. This is the same global LIFO stack Ctrl+Z / undo / redo
        use; calling this tool never mutates it.

        Returns:
            HistoryState with undo_depth, redo_depth, next_undo_text, and
            next_redo_text. The texts are stable English descriptions whatever
            the UI locale; the GUI's Edit menu keeps its translated labels.
        """
        result = await anyio.to_thread.run_sync(lambda: providers.call("get_history"))
        return HistoryState(**result)

    if r.writes_active:

        @r.tool(effect="plan_write", gate="write_token", toolset="core",
                additive=False, idempotent=False)
        async def undo() -> HistoryResult:
            """Undo exactly one command on the global GUI-shared history stack.

            This is a write tool and requires the Agent API token. The stack is
            global: an undo call may reverse a human GUI edit or an earlier
            agent edit, and one call reverses exactly one command. A move that
            created two command entries therefore needs two undo calls. History
            is not persisted in the project file. Calling undo when the stack is
            empty is an explicit refusal, not a successful no-op.
            """
            result = await anyio.to_thread.run_sync(lambda: providers.call("undo"))
            return HistoryResult(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="core",
                additive=False, idempotent=False)
        async def redo() -> HistoryResult:
            """Redo exactly one command on the global GUI-shared history stack.

            This is a write tool and requires the Agent API token. The stack is
            global: a redo call may reapply a human GUI edit or an earlier
            agent edit, and one call reapplies exactly one command. Calling
            redo when the stack is empty is an explicit refusal, not a
            successful no-op.
            """
            result = await anyio.to_thread.run_sync(lambda: providers.call("redo"))
            return HistoryResult(**result)
