"""Agent API tools: files (save, the exports, DXF import, print, templates, the recent list
and the document lifecycle).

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
* #823 adds the rest of the File menu. Every one of the eleven new tools is behind the
  write token, the four reads too (``list_dxf_layers``, ``list_printers``,
  ``list_plan_templates``, ``list_recent_plans``): they show files, devices and paths of
  the owner's machine, which the open surface deliberately leaves out (ADR-084, #823
  addendum).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal

import anyio

from open_garden_planner.agent_api.registry import doc_values
from open_garden_planner.core.agent.file_actions_schema import (
    DxfImportSummary,
    DxfLayerList,
    ImageExportResult,
    PlanTemplateList,
    PrinterList,
    PrintResult,
    RecentPlanList,
    RecentPlansCleared,
)
from open_garden_planner.core.agent.schema import ExportResult, PlanLifecycleResult
from open_garden_planner.services.agent.paths import read_path_rule, write_path_rule

if TYPE_CHECKING:
    from open_garden_planner.agent_api.providers import OperationDispatcher
    from open_garden_planner.agent_api.registry import Registrar


def register(r: Registrar, providers: OperationDispatcher) -> None:
    """Register the file tools on ``r``."""

    @r.tool(effect="file", gate="write_token", toolset="files", additive=False, idempotent=False,
            paths=("file_path",))
    @doc_values(path_rule=write_path_rule(".ogp"))
    async def save_plan(file_path: str | None = None) -> ExportResult:
        """Save the live plan to its ``.ogp`` file (Save), or to a new path (Save As).

        Args:
            file_path: Optional destination path. Omit to save to the
                currently open file — this requires a project already open,
                otherwise an error is raised (mirrors the GUI: a brand-new
                project always needs an explicit Save As first). Given a
                path, this becomes the project's file going forward, same as
                File > Save As. {path_rule}
        """
        result = await anyio.to_thread.run_sync(
            lambda: providers.call("save_plan", file_path=file_path)
        )
        return ExportResult(**result)

    @r.tool(effect="file", gate="write_token", toolset="files", additive=False, idempotent=True,
            paths=("file_path",))
    @doc_values(path_rule=write_path_rule(".pdf"))
    async def export_shopping_list_pdf(
        file_path: str | None = None,
    ) -> ExportResult:
        """Export the shopping list as a formatted PDF file.

        Includes the same rows as the Shopping List dialog's Export PDF button
        (rows ticked "Have" are excluded, and stored prices are applied).

        Args:
            file_path: Optional destination path (must end in ``.pdf``). Omit to
                write ``<plan>_shopping_list.pdf`` beside the open plan. {path_rule}
        """
        result = await anyio.to_thread.run_sync(
            lambda: providers.call("export_shopping_list_pdf", file_path=file_path)
        )
        return ExportResult(**result)

    @r.tool(effect="file", gate="write_token", toolset="files", additive=False, idempotent=True,
            paths=("file_path",))
    @doc_values(path_rule=write_path_rule(".pdf"))
    async def export_pdf(
        file_path: str | None = None,
        paper_size: Literal["A4", "A3", "Letter", "Legal"] = "A4",
        orientation: Literal["landscape", "portrait"] = "landscape",
        include_cover: bool = True,
        include_overview: bool = True,
        include_bed_details: bool = False,
        include_plant_list: bool = True,
        include_garden_notes: bool = False,
        include_harvest_summary: bool = False,
        include_legend: bool = True,
        author: str = "",
    ) -> ExportResult:
        """Export the full garden PDF report (cover, overview, plant list, legend).

        The options are those of File > Export PDF Report; each default is what the
        report always contained.

        Args:
            file_path: Optional destination path. Omit for a default name next
                to the open project (or the app's Documents folder). {path_rule}
            paper_size: 'A4', 'A3', 'Letter', or 'Legal'.
            orientation: 'landscape' or 'portrait'.
            include_cover: The cover page (plan name, author, date).
            include_overview: The overview page: the plan drawn to scale.
            include_bed_details: One page per bed with its plants. Off by default.
            include_plant_list: The plant list page.
            include_garden_notes: The garden notes (journal) page. Off by default.
            include_harvest_summary: The harvest summary page. Off by default.
            include_legend: The legend on the overview.
            author: The author named on the cover. Empty for none.
        """
        result = await anyio.to_thread.run_sync(
            lambda: providers.call(
                "export_pdf",
                file_path=file_path,
                paper_size=paper_size,
                orientation=orientation,
                include_cover=include_cover,
                include_overview=include_overview,
                include_bed_details=include_bed_details,
                include_plant_list=include_plant_list,
                include_garden_notes=include_garden_notes,
                include_harvest_summary=include_harvest_summary,
                include_legend=include_legend,
                author=author,
            )
        )
        return ExportResult(**result)

    @r.tool(effect="file", gate="write_token", toolset="files", additive=False, idempotent=True,
            paths=("file_path",))
    @doc_values(path_rule=write_path_rule(".dxf"))
    async def export_dxf(file_path: str | None = None) -> ExportResult:
        """Export the plan to a DXF drawing (visible, non-construction items only).

        Args:
            file_path: Optional destination path. Omit for a default name next
                to the open project (or the app's Documents folder). {path_rule}
        """
        result = await anyio.to_thread.run_sync(
            lambda: providers.call("export_dxf", file_path=file_path)
        )
        return ExportResult(**result)

    @r.tool(effect="file", gate="write_token", toolset="files", additive=False, idempotent=True,
            paths=("file_path",))
    @doc_values(path_rule=write_path_rule(".csv"))
    async def export_csv(
        kind: Literal["shopping_list", "harvest", "plant_list"] = "shopping_list",
        file_path: str | None = None,
    ) -> ExportResult:
        """Export a CSV: the shopping list, garden-wide harvest totals, or the plant list.

        Args:
            kind: 'shopping_list' (plants/seeds/materials to buy),
                'harvest' (per-species/year totals from the harvest log) or
                'plant_list' (every tree, shrub and perennial of the plan with its
                species data, as File > Export Plant List as CSV; row_count is the
                number of plants).
            file_path: Optional destination path. Omit for a default name next
                to the open project (or the app's Documents folder). {path_rule}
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
            garden_year: int | None = None,
        ) -> PlanLifecycleResult:
            """Discard the open plan and start a fresh, empty one.

            Without this an agent can only ever work on whatever plan the user
            happens to have open, so every session either inherits the user's
            document or is useless. The canvas keeps the current size unless
            you give one.

            The plan date follows the app's sun clock; a date set with set_sun_clock
            stays in effect for the new plan.

            This DISCARDS the open document, so it is refused when the plan
            has unsaved changes unless force=true. The GUI asks the user at
            that point; an agent cannot raise a prompt, so it must be told
            explicitly. Save first with save_plan if the work matters.

            Not an undo step: a new document resets the undo stack, so there is
            nothing to Ctrl+Z back to. The new plan starts clean and is not
            marked dirty until something is added to it.

            Fails if a dimension is not finite or is outside 50-100000 cm, if
            garden_year is outside 2000-2100, or if the plan is dirty and force
            is not set.

            Args:
                width_cm: Canvas width in centimetres. Omit to keep the
                    current width.
                height_cm: Canvas height in centimetres. Omit to keep the
                    current height.
                force: Discard unsaved changes instead of refusing.
                garden_year: Optional garden year (2000-2100) the new plan's
                    season starts with, as the New Project dialog's year field.
                    Setting a season counts as a change, so the new plan is then
                    marked as having unsaved changes. Omit for a plan without a
                    season.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "new_plan",
                    width_cm=width_cm,
                    height_cm=height_cm,
                    force=force,
                    garden_year=garden_year,
                )
            )
            return PlanLifecycleResult(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="files",
                additive=False, idempotent=False, paths=("file_path",))
        @doc_values(path_rule=read_path_rule())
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
                file_path: Path to the ``.ogp`` file to load. {path_rule}
                force: Discard unsaved changes instead of refusing.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call("open_plan", file_path=file_path, force=force)
            )
            return PlanLifecycleResult(**result)

        # -- #823: the rest of the File menu ------------------------------------------

        @r.tool(effect="file", gate="write_token", toolset="files",
                additive=False, idempotent=True, paths=("file_path",))
        @doc_values(path_rule=write_path_rule(".png"))
        async def export_png(
            file_path: str | None = None,
            dpi: int = 150,
            output_width_cm: float = 29.7,
        ) -> ImageExportResult:
            """Draw the plan to a PNG picture, as File > Export as PNG.

            The picture is the whole plan, drawn after the hours-of-sun map is up to
            date, so a call can take a few seconds. Its height follows the plan's
            aspect ratio: width_px = output_width_cm / 2.54 * dpi. Not an undo step:
            it writes a file and does not change the plan.

            Fails if dpi or output_width_cm is outside its range, if the picture
            would hold more than 100 million pixels, or if the folder of file_path
            does not exist.

            Args:
                file_path: Optional destination path; omit for a default name next
                    to the open plan (or in the Documents folder). {path_rule}
                dpi: Resolution, 72 to 600. The dialog offers 72, 150 (default) and
                    300.
                output_width_cm: The picture's width on paper in centimetres, 1 to
                    500. 29.7 is A4 landscape (default), 42.0 A3, 27.94 Letter.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "export_png",
                    file_path=file_path,
                    dpi=dpi,
                    output_width_cm=output_width_cm,
                )
            )
            return ImageExportResult(**result)

        @r.tool(effect="file", gate="write_token", toolset="files",
                additive=False, idempotent=True, paths=("file_path",))
        @doc_values(path_rule=write_path_rule(".svg"))
        async def export_svg(
            file_path: str | None = None,
            output_width_cm: float = 29.7,
        ) -> ImageExportResult:
            """Draw the plan to an SVG vector file, as File > Export as SVG.

            The file carries the plan's name as its title and "Created with Open
            Garden Planner" as its description. It is drawn after the hours-of-sun
            map is up to date. Not an undo step: it writes a file and does not
            change the plan.

            Fails if output_width_cm is outside 1-500 or the folder of file_path does
            not exist.

            Args:
                file_path: Optional destination path; omit for a default name next
                    to the open plan (or in the Documents folder). {path_rule}
                output_width_cm: The drawing's width on paper in centimetres, 1 to
                    500. 29.7 is A4 landscape (default).
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "export_svg", file_path=file_path, output_width_cm=output_width_cm
                )
            )
            return ImageExportResult(**result)

        @r.tool(effect="read", gate="write_token", toolset="files", paths=("file_path",))
        @doc_values(path_rule=read_path_rule())
        async def list_dxf_layers(file_path: str) -> DxfLayerList:
            """List the layers of a DXF file, before import_dxf reads it.

            These are the tick boxes of File > Import DXF. Changes nothing, and the
            file is only read.

            Fails if the file does not exist or cannot be read as a DXF drawing.

            Args:
                file_path: Path of the DXF drawing, used as given (any extension, as
                    the dialog's All Files filter allows). {path_rule}
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call("list_dxf_layers", file_path=file_path)
            )
            return DxfLayerList(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="files",
                additive=True, idempotent=False, paths=("file_path",))
        @doc_values(path_rule=read_path_rule())
        async def import_dxf(
            file_path: str,
            scale_factor: float = 1.0,
            layers: list[str] | None = None,
        ) -> DxfImportSummary:
            """Import a DXF drawing into the plan (one undoable step).

            Lines, open polylines, arcs (sampled in 32 segments) and splines (through
            their control points) become polylines, closed polylines become polygons,
            circles and ellipses stay circles and ellipses. A DXF's
            y axis points up like the plan's, so an entity north of another stays
            north of it; coordinates are multiplied by scale_factor to give scene
            centimetres. A DXF layer the plan has no layer of that name for becomes a
            new layer. One Ctrl+Z removes every imported object and the layers the
            import created.

            Fails if the file is missing or unreadable, scale_factor is outside
            0.001-10000, a name in layers is not in the file, or the file holds
            nothing importable (the plan is then unchanged).

            Args:
                file_path: Path of the DXF drawing, used as given (any extension, as
                    the dialog's All Files filter allows). {path_rule}
                scale_factor: DXF units to centimetres: 1.0 for a drawing in
                    centimetres, 0.1 for millimetres, 100 for metres.
                layers: Names of the DXF layers to import, from list_dxf_layers.
                    Omit to import every layer.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "import_dxf",
                    file_path=file_path,
                    scale_factor=scale_factor,
                    layers=layers,
                )
            )
            return DxfImportSummary(**result)

        @r.tool(effect="read", gate="write_token", toolset="files")
        async def list_printers() -> PrinterList:
            """List the printers the system offers, and which one is the default.

            Changes nothing. The names are what print_plan takes as printer_name.
            """
            result = await anyio.to_thread.run_sync(lambda: providers.call("list_printers"))
            return PrinterList(**result)

        @r.tool(effect="file", gate="write_token", toolset="files",
                additive=False, idempotent=False)
        async def print_plan(
            printer_name: str | None = None,
            scale_denominator: int = 0,
            include_grid: bool | None = None,
            include_labels: bool | None = None,
            include_legend: bool = True,
        ) -> PrintResult:
            """Print the plan on a printer, with no preview window.

            Sends a real print job: one paper sheet per page_count, A4 landscape.
            Use list_printers first and tell the user which printer it goes to. A
            printer that writes a file (such as "Microsoft Print to PDF") may open its
            own save dialog on the user's screen and wait there; for a file, use
            export_pdf instead. Not an undo step: it prints and does not change the plan.

            Fails if printer_name is not an installed printer, if there is no default
            printer, or if scale_denominator is not one of the offered scales.

            Args:
                printer_name: A name from list_printers. Omit for the default printer.
                scale_denominator: 0 to fit the plan on one page (default), or
                    20, 50, 100, 200 or 500 for a 1:N scale, which may span several
                    pages.
                include_grid: Print the grid. Omit to follow whether the canvas shows
                    its grid now.
                include_labels: Print the object labels. Omit to follow whether the
                    canvas shows labels now.
                include_legend: Print the footer with the plan's name, the scale and
                    the date (default true).
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "print_plan",
                    printer_name=printer_name,
                    scale_denominator=scale_denominator,
                    include_grid=include_grid,
                    include_labels=include_labels,
                    include_legend=include_legend,
                )
            )
            return PrintResult(**result)

        @r.tool(effect="read", gate="write_token", toolset="files")
        async def list_plan_templates() -> PlanTemplateList:
            """List the bundled example plans and the owner's own templates.

            Changes nothing. Each entry's path is what new_plan_from_template takes;
            kind says whether it is a bundled 'example' or a 'user' template.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call("list_plan_templates")
            )
            return PlanTemplateList(**result)

        @r.tool(effect="file", gate="write_token", toolset="files",
                additive=False, idempotent=True, paths=("file_path",))
        @doc_values(path_rule=write_path_rule(".ogp"))
        async def save_plan_as_template(
            name: str | None = None, file_path: str | None = None
        ) -> ExportResult:
            """Save the plan as a template, as File > Save as template.

            A template leaves out what is personal: the location, journal notes and
            pins, harvest and pest logs, soil tests, season links, crop history, seed
            inventory, manual tasks, shopping data, background images and photos.
            Geometry, species, layers, guilds and constraints stay. The open plan, its
            file name and its unsaved-changes state are not touched. An existing
            template of that name is replaced. Not an undo step: it writes a file.

            Pass exactly one of name and file_path. Fails if both or neither is
            given, if name has a path separator or another character a file name
            cannot hold, if the target is the open plan's own file or lies inside the
            bundled examples, if the folder of file_path does not exist, or if the
            template cannot be written.

            Args:
                name: A template name; the file goes into the app's templates folder
                    (where File > New from template... looks) and shows in
                    list_plan_templates.
                file_path: Instead of name, any destination path; the extension is
                    forced to .ogp. {path_rule}
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call("save_plan_as_template", name=name, file_path=file_path)
            )
            return ExportResult(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="files",
                additive=False, idempotent=False, paths=("file_path",))
        @doc_values(path_rule=read_path_rule())
        async def new_plan_from_template(
            file_path: str, force: bool = False
        ) -> PlanLifecycleResult:
            """Replace the open plan with a copy of a template or bundled example.

            The copy has NO FILE NAME yet: it counts as changed, it is not added to
            the recent list, and save_plan without file_path refuses, so save it with
            save_plan(file_path=...) when it should be kept. The template file itself
            is never written.

            This REPLACES the open document, so it is refused when the plan has
            unsaved changes unless force=true. Tell the user about the unsaved changes
            first. Not an undo step: a new document resets the undo stack.

            Fails if file_path is not an existing .ogp file or cannot be read as a
            plan, or if the plan is dirty and force is not set.

            Args:
                file_path: A path from list_plan_templates. {path_rule}
                force: Discard unsaved changes instead of refusing.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "new_plan_from_template", file_path=file_path, force=force
                )
            )
            return PlanLifecycleResult(**result)

        @r.tool(effect="read", gate="write_token", toolset="files")
        async def list_recent_plans() -> RecentPlanList:
            """List the plans File > Open Recent shows, most recent first.

            Changes nothing. exists is false for a file that is gone; open_plan takes
            a file_path from here.
            """
            result = await anyio.to_thread.run_sync(lambda: providers.call("list_recent_plans"))
            return RecentPlanList(**result)

        @r.tool(effect="app_data", gate="write_token", toolset="files",
                additive=False, idempotent=True)
        async def clear_recent_plans() -> RecentPlansCleared:
            """Empty the recent-plans list (File > Open Recent > Clear Recent Projects).

            Only the list is emptied; no plan file is touched. Not an undo step: the
            list is an app-wide setting, not part of the plan.

            Fails if the list is already empty.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call("clear_recent_plans")
            )
            return RecentPlansCleared(**result)
