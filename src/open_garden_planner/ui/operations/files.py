"""File operations (US-D1.4, #365, #813): save, export, new and open.

The file writes (``save_plan`` and the three exports) write a file to disk and do
not change the plan, so they push no undo step; ``new_plan`` and ``open_plan``
replace the open document, which resets the undo stack. All six are therefore
declared not undoable. ``export_pdf`` paints the sun map, so it runs behind the
sun-map export gate (``waits_for_sun_map``).

The unsaved-changes guard of ``new_plan``/``open_plan`` lives in the body, not in a
dialog: the GUI asks the user; an operation takes the answer as ``force``.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from open_garden_planner.core.operations import operation
from open_garden_planner.services.agent.exports import (
    export_csv_file,
    export_dxf_file,
    export_pdf_file,
    save_plan_file,
)

if TYPE_CHECKING:
    from open_garden_planner.ui.operations.context import OpContext

#: Why a file write pushes no undo step.
FILE_REASON = "It writes a file to disk and does not change the plan."
#: Why replacing the document pushes no undo step.
DOCUMENT_REASON = "It replaces the open document, which resets the undo stack."


@operation(domain="files", effect="file", gate="write_token",
           undo="not_undoable", reason=FILE_REASON)
def save_plan(ctx: OpContext, *, file_path: str | None) -> dict[str, Any]:
    """Save the live plan to its ``.ogp`` file, or to ``file_path`` (Save As)."""
    result = save_plan_file(ctx.scene, ctx.project_manager, ctx.soil_service, file_path)
    # The same end of a showcase the menu's Save has (#795): a saved example copy
    # is the user's plan, whoever saved it.
    ctx.end_showcase_after_save(Path(result["file_path"]))
    return result


@operation(domain="files", effect="plan_write", gate="write_token",
           undo="not_undoable", reason=DOCUMENT_REASON)
def new_plan(
    ctx: OpContext,
    *,
    width_cm: float | None = None,
    height_cm: float | None = None,
    force: bool = False,
) -> dict[str, Any]:
    """Main-thread body of ``new_plan``.

    Reuses ``_new_project_document`` — the same method File > New runs
    after its dialog, so there is exactly one new-document path.
    """
    from open_garden_planner.services.agent.exports import validate_new_plan

    ctx.flush_pending_panel_edits()
    if ctx.project_manager.is_dirty and not force:
        raise ValueError(
            "The open plan has unsaved changes. Re-run with force=true to "
            "discard them and start a new plan, or save it first with "
            "save_plan. (The GUI asks the user at this point; an agent "
            "cannot, so it must be told.)"
        )

    # Read BEFORE the mutation: after _new_project_document the plan is
    # clean by construction, so reading it afterwards would always report
    # False and the agent would never learn that it just discarded work.
    was_dirty = bool(ctx.project_manager.is_dirty)

    plan_width, plan_height = validate_new_plan(
        width_cm, height_cm, ctx.scene.width_cm, ctx.scene.height_cm
    )
    ctx.new_document(width_cm=plan_width, height_cm=plan_height)
    return {
        "file_path": None,
        "width_cm": plan_width,
        "height_cm": plan_height,
        "was_dirty": was_dirty,
    }


@operation(domain="files", effect="plan_write", gate="write_token",
           undo="not_undoable", reason=DOCUMENT_REASON)
def open_plan(ctx: OpContext, *, file_path: str, force: bool = False) -> dict[str, Any]:
    """Main-thread body of ``open_plan``.

    Path handling deliberately mirrors ``save_plan`` and NOT a sandbox:
    this server is loopback-only (ADR-033), so a local MCP client already
    has the same filesystem access as the OS user account. Inventing a
    stricter rule here than the export tools enforce would be a policy the
    rest of the surface does not hold. What IS enforced is the part that
    prevents a silent surprise: the file must exist, and the extension
    must be ``.ogp``.
    """
    from open_garden_planner.services.agent.exports import validate_open_plan

    ctx.flush_pending_panel_edits()
    if ctx.project_manager.is_dirty and not force:
        raise ValueError(
            "The open plan has unsaved changes. Re-run with force=true to "
            "discard them and open another plan, or save it first with "
            "save_plan. (The GUI asks the user at this point; an agent "
            "cannot, so it must be told.)"
        )

    resolved = validate_open_plan(file_path)
    # Read before the load, which resets the flag.
    was_dirty = bool(ctx.project_manager.is_dirty)
    # _load_project_file RAISES on a parse failure, which is what an agent
    # needs. The GUI's _open_project_file is the same call wrapped in a
    # modal QMessageBox, which an agent must never raise on its behalf.
    ctx.load_project_file(str(resolved))
    # #865: a bundled example is loaded as an UNTITLED COPY, so the document's
    # identity is the manager's, never the path this call was given. Reporting
    # `resolved` would claim a file the user cannot save over.
    current = ctx.project_manager.current_file
    return {
        "file_path": str(current) if current is not None else None,
        "opened_as_copy": current is None,
        "width_cm": ctx.scene.width_cm,
        "height_cm": ctx.scene.height_cm,
        # A load resets the dirty flag, so read it BEFORE, for the same
        # reason new_plan does.
        "was_dirty": was_dirty,
    }


@operation(domain="files", effect="file", gate="write_token",
           undo="not_undoable", reason=FILE_REASON, waits_for_sun_map=True)
def export_pdf(
    ctx: OpContext,
    *,
    file_path: str | None,
    paper_size: Literal["A4", "A3", "Letter", "Legal"],
    orientation: Literal["landscape", "portrait"],
) -> dict[str, Any]:
    """Render the full garden PDF report."""
    return export_pdf_file(ctx.scene, ctx.project_manager, file_path, paper_size, orientation)


@operation(domain="files", effect="file", gate="write_token",
           undo="not_undoable", reason=FILE_REASON)
def export_dxf(ctx: OpContext, *, file_path: str | None) -> dict[str, Any]:
    """Export the plan to a DXF drawing."""
    return export_dxf_file(ctx.scene, ctx.project_manager, file_path)


@operation(domain="files", effect="file", gate="write_token",
           undo="not_undoable", reason=FILE_REASON)
def export_csv(
    ctx: OpContext,
    *,
    kind: Literal["shopping_list", "harvest"],
    file_path: str | None,
) -> dict[str, Any]:
    """Export a CSV: the shopping list or the garden-wide harvest totals."""
    return export_csv_file(ctx.scene, ctx.project_manager, ctx.soil_service, kind, file_path)
