"""In-process Agent API toolset for the Garden Assistant (ADR-092, #1282).

The server built here has no socket, port or external token: it is the same
``build_server`` registry wired to the injected operation dispatcher and an
explicit ``write_auth`` callback.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from open_garden_planner.assistant.catalog import (
    ToolCatalogSplit,
    build_tool_search_capability,
    split_tool_catalog,
)

if TYPE_CHECKING:
    from open_garden_planner.agent_api.providers import OperationDispatcher
    from open_garden_planner.agent_api.registry import Registration
    from open_garden_planner.agent_api.server import AgentMCP

READ_ONLY_ERROR_MESSAGE = "Plan changes are switched off for the assistant."


class InProcessToolset:
    """Owns the private in-process MCP server and its lazy PydanticAI toolset."""

    def __init__(
        self, providers: OperationDispatcher, *, writes_enabled: bool = False
    ) -> None:
        from open_garden_planner.agent_api.server import build_server

        self._providers = providers
        self._writes_enabled = bool(writes_enabled)
        self._writes_allowed = bool(writes_enabled)
        self._server: AgentMCP = build_server(
            providers,
            writes_enabled=self._writes_enabled,
            write_auth=self._check_write_auth,
        )
        self._catalog = split_tool_catalog(self._server.registrations)
        self._toolset: Any | None = None
        self._tool_search: Any | None = None

    @property
    def server(self) -> AgentMCP:
        return self._server

    @property
    def writes_enabled(self) -> bool:
        """Whether this server was built in writes-enabled mode."""
        return self._writes_enabled

    @property
    def writes_allowed(self) -> bool:
        """Whether the write-auth callback currently permits write calls."""
        return self._writes_allowed

    @property
    def catalog(self) -> ToolCatalogSplit:
        return self._catalog

    @property
    def toolset(self) -> Any:
        """The PydanticAI ``MCPToolset``, constructed lazily."""
        if self._toolset is None:
            from open_garden_planner.assistant.providers import (
                prepare_pydantic_ai_env,
            )

            prepare_pydantic_ai_env()
            from pydantic_ai.mcp import MCPToolset

            self._toolset = MCPToolset(
                self._server, tool_error_behavior="failed"
            )
        return self._toolset

    @property
    def tool_search(self) -> Any:
        """The PydanticAI ``ToolSearch`` capability over deferred tools."""
        if self._tool_search is None:
            self._tool_search = build_tool_search_capability(self._catalog.deferred)
        return self._tool_search

    def set_writes_allowed(self, allowed: bool) -> None:
        """Update the second-line write callback without rebuilding the server."""
        self._writes_allowed = bool(allowed)

    def registration_for(self, tool_name: str) -> Registration | None:
        """Return the registration for ``tool_name``, if it is registered."""
        return self._catalog.registrations.get(tool_name)

    def _check_write_auth(self) -> None:
        if not self._writes_allowed:
            from open_garden_planner.agent_api.server import WriteAuthError

            raise WriteAuthError(READ_ONLY_ERROR_MESSAGE)
