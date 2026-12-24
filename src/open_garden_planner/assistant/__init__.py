"""The Qt-free Garden Assistant engine package (ADR-092, issue #1282).

Importing this package is intentionally lightweight: it re-exports pure
configuration, event, prompt and catalog types only.  ``pydantic_ai``, the
provider SDKs, ``fastmcp`` and the in-process MCP server are imported lazily
when a toolset or a session is actually created.
"""

from __future__ import annotations

from open_garden_planner.assistant.catalog import (
    CORE_READ_TOOLS,
    CORE_TOOLS,
    CORE_WRITE_TOOLS,
    VISIBLE_BUDGET_CHARS_READ_ONLY,
    VISIBLE_BUDGET_CHARS_WRITES_ON,
    ToolCatalogSplit,
    split_tool_catalog,
)
from open_garden_planner.assistant.config import (
    DEFAULT_REQUEST_LIMIT,
    DEFAULT_TOOL_CALLS_LIMIT,
    DEFAULT_TOTAL_TOKENS_LIMIT,
    LOCAL_PRESETS,
    PROVIDERS,
    AssistantConfig,
    ProviderKind,
    SecretKey,
    TurnContext,
)
from open_garden_planner.assistant.events import (
    AssistantEvent,
    AssistantUsage,
    RunFailedEvent,
    TextDeltaEvent,
    ToolCallFinishedEvent,
    ToolCallStartedEvent,
    TurnFinishedEvent,
    extract_affected_item_ids,
    scrub_secret,
    summarize_tool_result,
)
from open_garden_planner.assistant.prompts import (
    SYSTEM_PROMPT_V1,
    SYSTEM_PROMPT_VERSION,
    build_system_prompt,
    format_turn_input,
)

__all__ = [
    "AssistantConfig",
    "AssistantEvent",
    "AssistantUsage",
    "CORE_READ_TOOLS",
    "CORE_TOOLS",
    "CORE_WRITE_TOOLS",
    "DEFAULT_REQUEST_LIMIT",
    "DEFAULT_TOOL_CALLS_LIMIT",
    "DEFAULT_TOTAL_TOKENS_LIMIT",
    "LOCAL_PRESETS",
    "PROVIDERS",
    "ProviderKind",
    "RunFailedEvent",
    "SYSTEM_PROMPT_V1",
    "SYSTEM_PROMPT_VERSION",
    "SecretKey",
    "TextDeltaEvent",
    "ToolCallFinishedEvent",
    "ToolCallStartedEvent",
    "ToolCatalogSplit",
    "TurnContext",
    "TurnFinishedEvent",
    "VISIBLE_BUDGET_CHARS_READ_ONLY",
    "VISIBLE_BUDGET_CHARS_WRITES_ON",
    "build_system_prompt",
    "extract_affected_item_ids",
    "format_turn_input",
    "scrub_secret",
    "split_tool_catalog",
    "summarize_tool_result",
]
