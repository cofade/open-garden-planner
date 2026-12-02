"""Agent API resources (US-D1.5): the plan, its raw snapshot, a canvas PNG, the
diagnostics, the bundled species and examples, and the plant lists.

A resource handler is zero-argument, and the SDK serialises whatever it returns:
``bytes`` as a blob with the declared MIME type, ``str`` as text, anything else
(a pydantic model, a ``dict``/``list``) as JSON.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import anyio

from open_garden_planner.agent_api.diagnostics import diagnostics_from_records
from open_garden_planner.core.agent.mapping import plan_summary_from_snapshot
from open_garden_planner.core.agent.schema import Diagnostic, PlanSummary
from open_garden_planner.services.agent.render import DEFAULT_IMAGE_PX
from open_garden_planner.services.bundled_species_db import get_species_db

if TYPE_CHECKING:
    from open_garden_planner.agent_api.providers import OperationDispatcher
    from open_garden_planner.agent_api.registry import Registrar


def register(r: Registrar, providers: OperationDispatcher) -> None:
    """Register the resources on ``r``."""

    @r.resource("garden://plan", mime_type="application/json")
    async def plan_resource() -> PlanSummary:
        """The curated plan summary — same data as get_plan_summary()."""
        snapshot = await anyio.to_thread.run_sync(lambda: providers.call("snapshot"))
        return plan_summary_from_snapshot(snapshot)

    @r.resource("garden://plan/raw", mime_type="application/json")
    async def plan_raw_resource() -> dict[str, Any]:
        """The underlying .ogp-shaped snapshot dict, uncurated."""
        return await anyio.to_thread.run_sync(lambda: providers.call("snapshot"))

    @r.resource("garden://canvas.png", mime_type="image/png")
    async def canvas_png_resource() -> bytes:
        """A PNG render of the full live canvas (no region/layer filtering)."""
        result = await anyio.to_thread.run_sync(
            lambda: providers.call(
                "render", region=None, layers=None, image_width_px=DEFAULT_IMAGE_PX
            )
        )
        png: bytes = result["png_bytes"]
        return png

    @r.resource("garden://diagnostics", mime_type="application/json")
    async def diagnostics_resource() -> list[Diagnostic]:
        """The plan's current warnings — same data as get_diagnostics()."""
        records = await anyio.to_thread.run_sync(lambda: providers.call("diagnostics"))
        return diagnostics_from_records(records)

    @r.resource("garden://species", mime_type="application/json")
    async def species_resource() -> list[dict[str, Any]]:
        """The bundled species database (static data — no main-thread hop needed).

        Still offloaded to a worker thread (not called inline) so the
        first-call JSON load/parse can never block the uvicorn event loop,
        matching every other resource/tool handler here.
        """
        return await anyio.to_thread.run_sync(lambda: list(get_species_db().values()))

    @r.resource("garden://examples", mime_type="application/json")
    async def examples_resource() -> list[dict[str, Any]]:
        """Bundled offline examples; opening remains a GUI action."""
        from open_garden_planner.config.settings import active_language
        from open_garden_planner.services.example_library import examples_resource as catalog

        return catalog(active_language())

    @r.resource("garden://plant-lists", mime_type="application/json")
    async def plant_lists_resource() -> list[dict[str, Any]]:
        """User-defined plant lists and favorites catalog (US-G4)."""
        if providers.has("get_plant_lists"):
            return await anyio.to_thread.run_sync(lambda: providers.call("get_plant_lists"))

        def _get_lists() -> list[dict[str, Any]]:
            from open_garden_planner.models.plant_lists import (
                get_plant_list_store,
            )

            store = get_plant_list_store()
            result: list[dict[str, Any]] = []
            for pl in store.all_lists():
                result.append(
                    {
                        "id": pl.id,
                        "name": pl.name,
                        "description": pl.description,
                        "entries": [
                            {
                                "id": entry.id,
                                "species_key": entry.species_key,
                                "common_name": entry.species.common_name
                                if entry.species
                                else "",
                                "scientific_name": entry.species.scientific_name
                                if entry.species
                                else "",
                                "note": entry.note,
                                "added_at": entry.added_at,
                            }
                            for entry in pl.entries
                        ],
                    }
                )
            return result

        return await anyio.to_thread.run_sync(_get_lists)
