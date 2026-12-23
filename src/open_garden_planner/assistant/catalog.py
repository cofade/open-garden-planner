"""Core/deferred tool catalog and discovery search for the assistant (ADR-092).

The curated core set is always visible to the model; the long tail is withheld
with ``defer_loading`` and discovered through PydanticAI's ``ToolSearch``.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from open_garden_planner.agent_api.registry import Registration

CORE_READ_TOOLS: frozenset[str] = frozenset(
    {
        "get_plan_summary",
        "get_diagnostics",
        "list_objects",
        "get_object",
        "find_objects",
        "get_geometry",
        "list_layers",
        "list_object_properties",
        "list_creatable_types",
        "get_selection",
        "get_view_state",
        "search_plant_catalog",
        "get_history",
    }
)

CORE_WRITE_TOOLS: frozenset[str] = frozenset(
    {
        "create_object",
        "move_object",
        "set_object_position",
        "delete_object",
        "place_plant",
        "set_object_properties",
    }
)

CORE_TOOLS: frozenset[str] = CORE_READ_TOOLS | CORE_WRITE_TOOLS

VISIBLE_BUDGET_CHARS_WRITES_ON = 32_000
VISIBLE_BUDGET_CHARS_READ_ONLY = 16_000


@dataclass(frozen=True)
class ToolCatalogSplit:
    """The split of one server's registered tools into visible and deferred."""

    visible: tuple[str, ...]
    deferred: tuple[str, ...]
    registrations: dict[str, Registration]


def split_tool_catalog(registrations: Sequence[Registration]) -> ToolCatalogSplit:
    """Split registered tools into the core visible set and the deferred tail."""
    visible: list[str] = []
    deferred: list[str] = []
    by_name: dict[str, Registration] = {}
    for registration in registrations:
        if registration.kind != "tool" or not registration.registered:
            continue
        by_name[registration.name] = registration
        if registration.name in CORE_TOOLS:
            visible.append(registration.name)
        else:
            deferred.append(registration.name)
    return ToolCatalogSplit(
        visible=tuple(visible),
        deferred=tuple(deferred),
        registrations=by_name,
    )


def _tool_name(tool: Any) -> str:
    name = getattr(tool, "name", "")
    return name if isinstance(name, str) else str(name)


def search_deferred_tools(
    ctx: Any, queries: Sequence[str], tools: Sequence[Any]
) -> list[str]:
    """Rank deferred tool names for a ``ToolSearch`` query.

    Order: exact name match, underscore-to-space normalized exact name match,
    name substring match (queries of 3+ characters), then PydanticAI's public
    ``keywords_search`` results.  Duplicates keep their first-seen position.
    """
    names = [_tool_name(tool) for tool in tools]
    lowered = [name.lower() for name in names]
    normalized = [name.replace("_", " ") for name in lowered]

    cleaned: list[tuple[str, str]] = []
    for raw_query in queries:
        query = str(raw_query).strip().lower()
        if query:
            cleaned.append((query, query.replace("_", " ")))

    ranked: list[str] = []
    seen: set[str] = set()

    def add(name: str) -> None:
        if name not in seen:
            seen.add(name)
            ranked.append(name)

    for query, _query_norm in cleaned:
        for name, lower in zip(names, lowered, strict=False):
            if lower == query:
                add(name)

    for _query, query_norm in cleaned:
        for name, norm in zip(names, normalized, strict=False):
            if norm == query_norm:
                add(name)

    for query, query_norm in cleaned:
        if len(query) < 3:
            continue
        for name, lower, norm in zip(
            names, lowered, normalized, strict=False
        ):
            if query in lower or query_norm in norm:
                add(name)

    if cleaned:
        from open_garden_planner.assistant.providers import prepare_pydantic_ai_env

        prepare_pydantic_ai_env()
        from pydantic_ai.capabilities import keywords_search

        for name in keywords_search(ctx, queries, tools):
            if name in names:
                add(name)

    return ranked


def build_tool_search_capability(
    deferred_names: Sequence[str], *, max_results: int = 10
) -> Any:
    """Build the ``ToolSearch`` capability over ``deferred_names``."""
    from open_garden_planner.assistant.providers import prepare_pydantic_ai_env

    prepare_pydantic_ai_env()
    from pydantic_ai.capabilities import ToolSearch

    return ToolSearch(
        strategy=search_deferred_tools,
        max_results=max_results,
        tools=list(deferred_names),
    )
