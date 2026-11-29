"""Plan-wide read operations (US-D1.2, #813): the live plan as data.

``snapshot`` is the ``.ogp``-shaped dict every curated read tool (``list_objects``,
``get_object``, ``list_layers``, ``get_plan_summary``, the resources and prompts)
is derived from; ``diagnostics`` is the plan's harvested warning flags.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from open_garden_planner.core.operations import operation

if TYPE_CHECKING:
    from open_garden_planner.ui.operations.context import OpContext


@operation(domain="plan", effect="read", gate="open")
def snapshot(ctx: OpContext) -> dict[str, Any]:
    """A read-only ``.ogp``-shaped dict of the live plan, as of the plan date."""
    return ctx.project_manager.snapshot_dict(ctx.scene, as_of_date=ctx.plan_date())


@operation(domain="plan", effect="read", gate="open")
def diagnostics(ctx: OpContext) -> list[dict[str, Any]]:
    """The plan's current warning-flag records."""
    return ctx.project_manager.diagnostics_snapshot(ctx.scene)
