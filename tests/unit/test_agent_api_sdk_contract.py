"""The MCP SDK features the Agent API relies on exist in the installed version (#811).

``pyproject.toml`` declares ``mcp>=1.23,<2.0``, but CI only ever installs the locked
version, so nothing else would notice a resolvable older release that lacks these.
Epic #810 (ADR-084) labels every tool with MCP ``ToolAnnotations`` and keeps typed
results as structured output; both reach the SDK through ``FastMCP.add_tool``.
"""

from __future__ import annotations

import inspect

from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations


def test_add_tool_accepts_annotations_and_structured_output() -> None:
    params = inspect.signature(FastMCP.add_tool).parameters
    assert "annotations" in params
    assert "structured_output" in params


def test_tool_annotations_carry_the_four_hints() -> None:
    fields = set(ToolAnnotations.model_fields)
    assert {"readOnlyHint", "destructiveHint", "idempotentHint", "openWorldHint"} <= fields
