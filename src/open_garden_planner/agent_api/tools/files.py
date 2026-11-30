"""Agent API tools: files (save, the PDF/DXF/CSV exports, and the document lifecycle).

Every tool here is behind the write gate: registered only when writes are on, plus
a token on every call (ADR-036).

* ``save_plan``, ``export_pdf``, ``export_dxf`` and ``export_csv`` write a file at a
  path the caller may choose and overwrite an existing file there without asking.
  Without the token any local program could make the app do that, so they moved
  behind the gate (the owner's decision of 2026-11-09, ADR-084, #812). They are
  declared one level shallower than ``new_plan``/``open_plan``, outside the
  ``if r.writes_active:`` block: they were open tools before, and keeping their
  indentation keeps their docstrings, and so their published descriptions,
  byte-identical. The registrar's own gate leaves them out while writes are off.
* ``new_plan`` and ``open_plan`` REPLACE the open document and can discard unsaved
  work, which is strictly more destructive than ``delete_object``, so they take the
  same double gate as the scene writes (issue #365).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal

import anyio

from open_garden_planner.core.agent.schema import ExportResult, PlanLifecycleResult

if TYPE_CHECKING:
    from open_garden_planner.agent_api.providers import AgentProviders
    from open_garden_planner.agent_api.registry import Registrar


def register(r: Registrar, providers: AgentProviders) -> None:
    """Register the file tools on ``r``."""

    @r.tool(effect="file", gate="write_token", toolset="files", additive=False, idempotent=False)
    async def save_plan(file_path: str | None = None) -> ExportResult:
        """Save the live plan to its ``.ogp`` file (Save), or to a new path (Save As).

        Args:
            file_path: Optional destination path. Omit to save to the
                currently open file — this requires a project already open,
                otherwise an error is raised (mirrors the GUI: a brand-new
                project always needs an explicit Save As first). Given a
                path, this becomes the project's file going forward, same as
                File > Save As.
        """
        result = await anyio.to_thread.run_sync(
            lambda: providers.call("save_plan", file_path=file_path)
        )
        return ExportResult(**result)

    @r.tool(effect="file", gate="write_token", toolset="files", additive=False, idempotent=True)
    async def export_pdf(
        file_path: str | None = None,
        paper_size: Literal["A4", "A3", "Letter", "Legal"] = "A4",
        orientation: Literal["landscape", "portrait"] = "landscape",
    ) -> ExportResult:
        """Export the full garden PDF report (cover, overview, plant list, legend).

        Args:
            file_path: Optional destination path. Omit for a default name next
                to the open project (or the app's Documents folder).
            paper_size: 'A4', 'A3', 'Letter', or 'Legal'.
            orientation: 'landscape' or 'portrait'.
        """
        result = await anyio.to_thread.run_sync(
            lambda: providers.call(
                "export_pdf", file_path=file_path, paper_size=paper_size, orientation=orientation
            )
        )
        return ExportResult(**result)

    @r.tool(effect="file", gate="write_token", toolset="files", additive=False, idempotent=True)
    async def export_dxf(file_path: str | None = None) -> ExportResult:
        """Export the plan to a DXF drawing (visible, non-construction items only).

        Args:
            file_path: Optional destination path. Omit for a default name next
                to the open project (or the app's Documents folder).
        """
        result = await anyio.to_thread.run_sync(
            lambda: providers.call("export_dxf", file_path=file_path)
        )
        return ExportResult(**result)

    @r.tool(effect="file", gate="write_token", toolset="files", additive=False, idempotent=True)
    async def export_csv(
        kind: Literal["shopping_list", "harvest"] = "shopping_list",
        file_path: str | None = None,
    ) -> ExportResult:
        """Export a CSV: the shopping list, or garden-wide harvest totals.

        Args:
            kind: 'shopping_list' (plants/seeds/materials to buy) or
                'harvest' (per-species/year totals from the harvest log).
            file_path: Optional destination path. Omit for a default name next
                to the open project (or the app's Documents folder).
        """
        result = await anyio.to_thread.run_sync(
            lambda: providers.call("export_csv", kind=kind, file_path=file_path)
        )
        return ExportResult(**result)

    if r.writes_active:

        @r.tool(effect="plan_write", gate="write_token", toolset="files",
                additive=False, idempotent=False)
        async def new_plan(
            width_cm: float | None = None,
            height_cm: float | None = None,
            force: bool = False,
        ) -> PlanLifecycleResult:
            """Discard the open plan and start a fresh, empty one.

            Without this an agent can only ever work on whatever plan the user
            happens to have open, so every session either inherits the user's
            document or is useless. The canvas keeps the current size unless
            you give one.

            This DISCARDS the open document, so it is refused when the plan
            has unsaved changes unless force=true. The GUI asks the user at
            that point; an agent cannot raise a prompt, so it must be told
            explicitly. Save first with save_plan if the work matters.

            Not an undo step: a new document resets the undo stack, so there is
            nothing to Ctrl+Z back to. The new plan starts clean and is not
            marked dirty until something is added to it.

            Fails if a dimension is not finite or is outside 50-100000 cm, or
            if the plan is dirty and force is not set.

            Args:
                width_cm: Canvas width in centimetres. Omit to keep the
                    current width.
                height_cm: Canvas height in centimetres. Omit to keep the
                    current height.
                force: Discard unsaved changes instead of refusing.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "new_plan", width_cm=width_cm, height_cm=height_cm, force=force
                )
            )
            return PlanLifecycleResult(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="files",
                additive=False, idempotent=False)
        async def open_plan(file_path: str, force: bool = False) -> PlanLifecycleResult:
            """Load an existing ``.ogp`` garden plan from disk.

            Closes the round trip: with this, save_plan and new_plan, an agent
            can open a file the user names, work on it, and verify its own
            work without touching the GUI.

            This REPLACES the open document, so it is refused when the plan
            has unsaved changes unless force=true. The GUI asks the user at
            that point; an agent cannot raise a prompt, so it must be told
            explicitly.

            Not an undo step: loading a document resets the undo stack, so
            there is nothing to Ctrl+Z back to. Use force=false unless you are
            certain the open plan is disposable.

            Fails if the path is empty, is not a ``.ogp`` file, does not
            exist, is not a file, or if the file cannot be parsed; and if the
            plan is dirty and force is not set.

            A bundled example opens as an untitled copy: the result then has
            ``file_path: null`` and ``opened_as_copy: true``, because the first
            save must be a save-as and the installed file must never be written.

            Args:
                file_path: Path to the ``.ogp`` file to load.
                force: Discard unsaved changes instead of refusing.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call("open_plan", file_path=file_path, force=force)
            )
            return PlanLifecycleResult(**result)
