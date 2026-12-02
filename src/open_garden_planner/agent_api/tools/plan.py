"""Agent API tools: the plan as a whole (summary, creatable types, diagnostics)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import anyio

from open_garden_planner.agent_api.diagnostics import diagnostics_from_records
from open_garden_planner.core.agent.mapping import plan_summary_from_snapshot
from open_garden_planner.core.agent.schema import Diagnostic, PlanSummary

if TYPE_CHECKING:
    from open_garden_planner.agent_api.providers import OperationDispatcher
    from open_garden_planner.agent_api.registry import Registrar


def register(r: Registrar, providers: OperationDispatcher) -> None:
    """Register the plan-wide read tools on ``r``."""

    @r.tool(effect="read", gate="open", toolset="core")
    async def get_plan_summary() -> PlanSummary:
        """Summarise the garden plan currently open in the app.

        Returns object counts (beds, plants, other shapes), canvas size, layer
        names, the file name, and whether there are unsaved changes.
        """
        snapshot = await anyio.to_thread.run_sync(lambda: providers.call("snapshot"))
        return plan_summary_from_snapshot(snapshot)

    @r.tool(effect="read", gate="open", toolset="core")
    async def list_creatable_types() -> list[dict[str, Any]]:
        """List every object type the create_object tool accepts or refuses.

        Each entry gives the semantic type, its canonical geometry family,
        required and optional parameters, and (for deliberately excluded
        types) the reason. Use this discovery tool instead of parsing the
        create_object docstring or guessing whether a type wants dimensions
        or vertices.
        """
        roster: list[dict[str, Any]] = await anyio.to_thread.run_sync(
            lambda: providers.call("list_creatable_types")
        )
        return roster

    @r.tool(effect="read", gate="open", toolset="core")
    async def get_diagnostics(kind: str | None = None) -> list[Diagnostic]:
        """Report the plan's current warnings (the same ones shown as canvas badges).

        Covers companion conflicts, spacing overlaps, soil/pH mismatches,
        container capacity overruns, crop-rotation conflicts, and objects lying
        entirely outside the plan canvas (invisible in the app). Unlike
        list_objects/objects_in_region/get_object, these are NOT listed in
        stacking order.

        Args:
            kind: Optional filter — one of 'companion_conflict', 'spacing_overlap',
                'soil_mismatch', 'capacity_overrun', 'crop_rotation',
                'outside_canvas', 'guild_role_missing', 'guild_data_warning',
                'sun_mismatch', 'sun_evaluation'. Sun records are cached: this
                read never computes exposure. Ground-level estimates exclude
                only the receiving plant's own shadow. Unavailable evaluations
                have info severity and must not be interpreted as a passed check.
        """
        records = await anyio.to_thread.run_sync(lambda: providers.call("diagnostics"))
        return diagnostics_from_records(records, kind=kind)
