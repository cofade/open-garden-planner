"""Render operations (US-D1.3, L6.3, #813): pictures of the plan, read-only.

Both waits are stated on the spec and carried out by the dispatcher
(``AgentHost.dispatch``), not by special cases in a handler:

* ``render`` paints the sun map when it is shown, so it runs behind the sun-map
  export gate (``waits_for_sun_map``), which first lets a running calculation finish;
* ``render_3d`` waits up to 30 s for its hop (a 2048 px frame is milliseconds on a
  GPU but about a second on a software adapter, and the PNG is on the same hop), and
  a ``warming_up`` refusal (the engine an agent's first call started unseen, or the
  detail of the plants near its camera) is asked again for a bounded time (#736).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from open_garden_planner.core.operations import operation
from open_garden_planner.services.agent.render import render_canvas_image

if TYPE_CHECKING:
    from open_garden_planner.ui.operations.context import OpContext

#: The refusal code of a 3D view that is still building (``CaptureRefused.code``).
WARMING_UP = "warming_up"


@operation(domain="render", effect="read", gate="open", waits_for_sun_map=True)
def render(
    ctx: OpContext,
    *,
    region: tuple[float, float, float, float] | None,
    layers: list[str] | None,
    image_width_px: int,
) -> dict[str, Any]:
    """A PNG of the live plan: ``png_bytes`` plus what it shows."""
    return render_canvas_image(ctx.scene, region, layers, image_width_px)


@operation(domain="render", effect="read", gate="open", timeout_s=30.0,
           retry_codes=frozenset({WARMING_UP}))
def render_3d(
    ctx: OpContext,
    *,
    camera: tuple[tuple[float, float, float], tuple[float, float, float], float] | None,
    size: tuple[int, int],
) -> dict[str, Any]:
    """A picture of the 3D view (L6.3, ADR-034 addendum), from ``camera`` or the owner's own.

    Raises ``CaptureRefused`` with a clean sentence when the view is not open or still
    warming up; the dispatcher retries ``warming_up`` and passes every other refusal on.
    """
    from open_garden_planner.ui.view3d.quick3d.shots import PerspectiveShot

    shot = None if camera is None else PerspectiveShot(*camera)
    picture: dict[str, Any] = ctx.workspace.capture.agent_picture(size, shot)
    return picture
