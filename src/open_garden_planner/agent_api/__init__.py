"""Agent API: an opt-in, loopback-only MCP server embedded in the app.

Lets AI agents (Claude, Cursor, any MCP client) read and, behind the explicit
write gate, edit the garden plan currently open in Open Garden Planner. See
Package D / epic #237 and the parity epic #810 (ADR-084): every tool reaches its
operation through the app's :class:`OperationDispatcher`.

``AgentApiServer``/``build_server`` are imported lazily so merely importing this
package never pulls in ``mcp``/``uvicorn``.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

# The submodule attributes master had after ``import open_garden_planner.agent_api``
# (``agent_api.schema``, ``agent_api.mapping``): importing the #813 shims binds each to
# the moved module, so ``agent_api.schema is core.agent.schema``.
from open_garden_planner.agent_api import mapping as mapping
from open_garden_planner.agent_api import schema as schema
from open_garden_planner.agent_api.bridge import MainThreadBridge
from open_garden_planner.agent_api.diagnostics import diagnostics_from_records
from open_garden_planner.agent_api.providers import OperationDispatcher
from open_garden_planner.core.agent.mapping import plan_summary_from_snapshot
from open_garden_planner.core.agent.schema import (
    CurveGeometry,
    Diagnostic,
    ExportResult,
    GeometryAnchor,
    GeometryConstraint,
    GeometryPoint,
    GeometryResult,
    LeaderGeometry,
    Measurement,
    ObjectDetail,
    ObjectRef,
    PlanSummary,
    Render3DMeta,
    RenderMeta,
)

if TYPE_CHECKING:
    from open_garden_planner.agent_api.server import (
        AgentApiServer,
        PortInUseError,
        build_server,
    )

__all__ = [
    "AgentApiServer",
    "CurveGeometry",
    "Diagnostic",
    "ExportResult",
    "GeometryAnchor",
    "GeometryConstraint",
    "GeometryPoint",
    "GeometryResult",
    "LeaderGeometry",
    "MainThreadBridge",
    "OperationDispatcher",
    "Measurement",
    "ObjectDetail",
    "ObjectRef",
    "PlanSummary",
    "PortInUseError",
    "Render3DMeta",
    "RenderMeta",
    "build_server",
    "diagnostics_from_records",
    "plan_summary_from_snapshot",
]

_LAZY = {"AgentApiServer", "PortInUseError", "build_server"}


def __getattr__(name: str) -> Any:
    """Lazily expose server symbols without forcing ``mcp``/``uvicorn`` at import."""
    if name in _LAZY:
        from open_garden_planner.agent_api import server as _server

        return getattr(_server, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
