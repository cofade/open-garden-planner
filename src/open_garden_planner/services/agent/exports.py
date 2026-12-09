"""File-producing tools for the Agent API (US-D1.4): save_plan, export_pdf, export_dxf, export_csv.

Unlike ``queries.py``/``diagnostics.py`` (deliberately Qt-free), this module
touches Qt (``CanvasScene``) and the filesystem — it writes real files to disk
by calling the exact same services the GUI's File > Export/Save menu already
calls (``PdfReportService``, ``DxfExportService``, ``ExportService``,
``ShoppingListService``, ``ProjectManager.save``). Each ``*_file`` function
must run on the Qt main thread (marshaled via ``MainThreadBridge.run_on_main``,
same as the other providers).

Path handling is the one policy of ``services/agent/paths.py`` (#1175): with no
dialog available to an agent caller, ``resolve_export_path`` picks a default location
via the same ``app/paths.py`` chokepoint (the #199/#204 data-loss fix) the GUI dialogs
use — next to the currently open project, or ``<Documents>/Open Garden Planner`` if
nothing is open yet. An explicit path is honored as given (``~`` expanded, relative to
the plan's folder, suffix forced after trailing dots and spaces, parent directory must
already exist) — this server is loopback-only (ADR-033): a local MCP client already has
the same filesystem access as the OS user account, so path sandboxing beyond "parent
must exist" would not add real protection, only avoid a typo silently creating a
surprise directory tree. The agent's refusals (an NTFS stream, a network path) run in
the registrar before the tool body, so the GUI's own dialogs are not affected.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from open_garden_planner.core.operations import AGENT_CALL
from open_garden_planner.core.plan_io import validate_canvas_size
from open_garden_planner.services.agent.paths import (
    ExportRefused,
    check_agent_path,
    resolve_export_path,
    resolve_input_path,
    resolve_plan_relative,
)
from open_garden_planner.services.dxf_service import DxfExportService
from open_garden_planner.services.export_service import ExportService
from open_garden_planner.services.pdf_report_service import PdfReportOptions, PdfReportService
from open_garden_planner.services.shopping_list_service import ShoppingListService

if TYPE_CHECKING:
    from open_garden_planner.core.project import ProjectManager
    from open_garden_planner.services.soil_service import SoilService
    from open_garden_planner.ui.canvas.canvas_scene import CanvasScene

CsvKind = Literal["shopping_list", "harvest", "plant_list"]
PaperSize = Literal["A4", "A3", "Letter", "Legal"]
Orientation = Literal["landscape", "portrait"]

#: The module's public names, including the path helpers moved to
#: ``services/agent/paths.py`` (#1175): old imports of ``agent_api.exports`` keep working.
__all__ = [
    "CsvKind",
    "DEFAULT_OUTPUT_WIDTH_CM",
    "ExportRefused",
    "MAX_PNG_PIXELS",
    "OUTPUT_WIDTH_RANGE_CM",
    "Orientation",
    "PNG_DPI_RANGE",
    "PaperSize",
    "SVG_DESCRIPTION",
    "export_csv_file",
    "export_dxf_file",
    "export_pdf_file",
    "export_shopping_list_pdf_file",
    "export_png_file",
    "export_svg_file",
    "resolve_export_path",
    "resolve_input_path",
    "resolve_plan_relative",
    "save_plan_file",
    "validate_new_plan",
    "validate_open_plan",
    "validate_output_width",
]


# ---------------------------------------------------------------------------
# Document lifecycle (issue #365): new_plan / open_plan
#
# Qt-free validation only. The actual new/open work is deliberately NOT here —
# it reuses the GUI's own ``_new_project_document`` / ``_load_project_file``,
# because a second implementation of "replace the open document" is exactly
# the drift the codebase's one-seam discipline exists to prevent.
# ---------------------------------------------------------------------------

#: Canvas bounds accepted by ``new_plan``. A floor keeps a plan large enough
#: to be usable; a ceiling keeps a typo'd 1e9 from asking the view to lay out
#: an absurd scene. The GUI's New Project dialog is the reference for the
#: ordinary range; this only has to stop the absurd.


def validate_new_plan(
    width_cm: float | None,
    height_cm: float | None,
    current_width_cm: float,
    current_height_cm: float,
) -> tuple[float, float]:
    """Resolve and check ``new_plan``'s canvas size.

    Omitting a dimension reuses the CURRENT canvas's, so ``new_plan()`` is a
    clean slate at the size the user was already working at — the agent-
    equivalent of accepting the GUI dialog's pre-filled values. Supplying only
    one dimension is allowed and keeps the other.

    Refuses non-finite and out-of-range values rather than clamping: a clamped
    canvas is a silently different plan than the agent asked for.
    """
    resolved_width = current_width_cm if width_cm is None else float(width_cm)
    resolved_height = current_height_cm if height_cm is None else float(height_cm)
    return validate_canvas_size(resolved_width, resolved_height)


def validate_open_plan(
    file_path: str, *, project_manager: ProjectManager, any_suffix: bool = False
) -> Path:
    """Resolve and check ``open_plan``'s target file.

    ``any_suffix`` drops the ``.ogp`` check for File > Open, whose dialog offers All
    Files (the GUI's own path; the agent's tool never passes it, #826 group B).

    A relative path joins the open plan's folder (or the app's Documents folder when
    the plan is unsaved) — the same rule ``save_plan`` has used since US-D1.4, never
    the process's working folder (#1175).

    Mirrors ``resolve_export_path``'s position rather than inventing a stricter
    one: this server is loopback-only (ADR-033), so a local MCP client already
    has the same filesystem access as the OS user account, and a sandbox would
    add no real protection. What IS enforced is what prevents a silent
    surprise — the file must exist, be a file, and carry the ``.ogp`` suffix.
    """
    raw = (file_path or "").strip()
    if not raw:
        raise ValueError("A plan file path is required.")
    path = resolve_plan_relative(raw, project_manager=project_manager)
    if not any_suffix and path.suffix.lower() != ".ogp":
        raise ValueError(f"A garden plan must be a .ogp file, got {path.name!r}.")
    if not path.exists():
        raise ValueError(f"No such plan file: {path}")
    if not path.is_file():
        raise ValueError(f"Not a file: {path}")
    return path


#: Bounds of ``export_png`` (#823). The dpi range is the dialog's three presets widened
#: to the printable extremes; the width one is a sheet of paper at both ends.
PNG_DPI_RANGE = (72, 600)
OUTPUT_WIDTH_RANGE_CM = (1.0, 500.0)
#: The most pixels one PNG may hold. A 32-bit pixel is 4 bytes, so this is 400 MB in
#: memory while the picture is painted; Qt gives a null image (and no error) beyond
#: what the machine can allocate, so the size is refused up front.
MAX_PNG_PIXELS = 100_000_000
#: The A4 landscape width the GUI's SVG export uses, and the PNG dialog's default.
DEFAULT_OUTPUT_WIDTH_CM = ExportService.PAPER_A4_LANDSCAPE_WIDTH_CM
#: The ``<desc>`` of every SVG the app writes.
SVG_DESCRIPTION = "Created with Open Garden Planner"


def validate_output_width(output_width_cm: float) -> float:
    """``output_width_cm`` as a float inside ``OUTPUT_WIDTH_RANGE_CM``, or refuse."""
    low, high = OUTPUT_WIDTH_RANGE_CM
    if isinstance(output_width_cm, bool) or not isinstance(output_width_cm, (int, float)):
        raise ExportRefused("width_out_of_range", "output_width_cm must be a number of centimetres.")
    width = float(output_width_cm)
    if not (math.isfinite(width) and low <= width <= high):
        raise ExportRefused(
            "width_out_of_range",
            f"output_width_cm must lie between {low:g} and {high:g} (the width of the "
            f"picture on paper, in centimetres); got {output_width_cm!r}.",
        )
    return width


def export_png_file(
    scene: CanvasScene,
    project_manager: ProjectManager,
    file_path: str | None,
    dpi: int,
    output_width_cm: float,
) -> dict[str, Any]:
    """Draw the plan to a PNG, as File > Export as PNG does; the size is checked first.

    Runs on the main thread, behind the sun-map gate (the operation declares it).
    """
    low, high = PNG_DPI_RANGE
    if isinstance(dpi, bool) or not isinstance(dpi, int) or not low <= dpi <= high:
        raise ExportRefused(
            "dpi_out_of_range",
            f"dpi must be a whole number between {low} and {high} (150 is a good "
            f"print quality); got {dpi!r}.",
        )
    width_cm = validate_output_width(output_width_cm)
    canvas_w, canvas_h = float(scene.width_cm), float(scene.height_cm)
    width_px, height_px = ExportService.calculate_image_size(canvas_w, canvas_h, width_cm, dpi)
    if width_px < 1 or height_px < 1 or width_px * height_px > MAX_PNG_PIXELS:
        raise ExportRefused(
            "too_many_pixels",
            f"A {width_px} x {height_px} pixel picture is outside what can be drawn "
            f"(1 to {MAX_PNG_PIXELS:,} pixels in all). Lower dpi or output_width_cm.",
        )
    resolved = resolve_export_path(
        file_path,
        default_filename=project_manager.file_stem + ".png",
        suffix=".png",
        project_manager=project_manager,
    )
    ExportService.export_to_png(scene, resolved, dpi=dpi, output_width_cm=width_cm)
    return {
        "file_path": str(resolved),
        "format": "png",
        "width_px": width_px,
        "height_px": height_px,
        "dpi": dpi,
        "output_width_cm": width_cm,
    }


def export_svg_file(
    scene: CanvasScene,
    project_manager: ProjectManager,
    file_path: str | None,
    output_width_cm: float,
) -> dict[str, Any]:
    """Draw the plan to an SVG, as File > Export as SVG does (same title and description)."""
    width_cm = validate_output_width(output_width_cm)
    resolved = resolve_export_path(
        file_path,
        default_filename=project_manager.file_stem + ".svg",
        suffix=".svg",
        project_manager=project_manager,
    )
    ExportService.export_to_svg(
        scene,
        resolved,
        output_width_cm=width_cm,
        title=project_manager.display_name,
        description=SVG_DESCRIPTION,
    )
    return {
        "file_path": str(resolved),
        "format": "svg",
        "width_px": None,
        "height_px": None,
        "dpi": None,
        "output_width_cm": width_cm,
    }


def save_plan_file(
    scene: CanvasScene,
    project_manager: ProjectManager,
    soil_service: SoilService,
    file_path: str | None,
) -> dict[str, Any]:
    """Save the live plan to ``.ogp`` — ``ProjectManager.save``, Save / Save As semantics.

    ``file_path is None`` requires a project already open (``current_file``
    set) — mirrors the GUI, where a brand-new project always needs an explicit
    Save-As dialog interaction before a filename exists; this tool won't
    silently invent one. Not overwrite-safe: an explicit ``file_path`` pointing
    at an unrelated existing file is overwritten without the confirmation a
    ``QFileDialog`` would give a human — acceptable only under the loopback
    trust model (ADR-033), same as every other file-producing tool here.

    Mirrors ``application._save_to_file`` exactly, including pruning stale
    shopping-list price entries (issue #178) before writing, so an agent-saved
    ``.ogp`` doesn't drift from what the GUI would have produced.
    """
    previous_file_path = project_manager.current_file
    if file_path is None:
        if previous_file_path is None:
            raise ExportRefused(
                "no_file",
                "No file is currently open — pass file_path to save as a new file."
            )
        resolved = previous_file_path
        if AGENT_CALL.get():
            # A no-arg save reuses the open plan's file: an agent must not write it
            # when the owner opened it on another computer (#1175 review).
            check_agent_path(str(resolved))
    else:
        resolved = resolve_export_path(file_path, suffix=".ogp", project_manager=project_manager)
    ShoppingListService(scene, soil_service, project_manager).prune_stale_prices()
    project_manager.save(scene, resolved)
    final_path = project_manager.current_file
    if final_path is None:
        raise RuntimeError("ProjectManager.save() did not set current_file.")
    return {
        "file_path": str(final_path),
        "format": "ogp",
        "row_count": None,
        "previous_file_path": (
            str(previous_file_path)
            if previous_file_path is not None and previous_file_path != final_path
            else None
        ),
    }


def export_pdf_file(
    scene: CanvasScene,
    project_manager: ProjectManager,
    file_path: str | None,
    paper_size: PaperSize,
    orientation: Orientation,
    *,
    include_cover: bool = True,
    include_overview: bool = True,
    include_bed_details: bool = False,
    include_plant_list: bool = True,
    include_garden_notes: bool = False,
    include_harvest_summary: bool = False,
    include_legend: bool = True,
    author: str = "",
    project_name: str | None = None,
    progress_callback: Callable[[int, int], None] | None = None,
) -> dict[str, Any]:
    """Render the full garden PDF report — same pipeline as File > Export PDF Report.

    Every option is keyword-only with today's default, so a caller that passes only the
    paper and the orientation gets the report it always did. The garden notes and the
    harvest logs are handed to the options only when their page is on, as the dialog's
    handler does. ``project_name`` and ``progress_callback`` are the GUI's: the dialog's
    name field and its progress bar.
    """
    resolved = resolve_export_path(
        file_path,
        default_filename=project_manager.file_stem + ".pdf",
        suffix=".pdf",
        project_manager=project_manager,
    )
    opts = PdfReportOptions(
        paper_size=paper_size,
        orientation=orientation,
        include_cover=include_cover,
        include_overview=include_overview,
        include_bed_details=include_bed_details,
        include_plant_list=include_plant_list,
        include_garden_notes=include_garden_notes,
        garden_journal_notes=(
            project_manager.garden_journal_notes if include_garden_notes else None
        ),
        include_harvest_summary=include_harvest_summary,
        harvest_logs=project_manager.harvest_logs if include_harvest_summary else None,
        include_legend=include_legend,
        project_name=project_name if project_name is not None else project_manager.display_name,
        author=author,
        north_angle_deg=project_manager.north_angle_deg,
    )
    PdfReportService.generate(scene, opts, resolved, progress_callback)
    return {"file_path": str(resolved), "format": "pdf", "row_count": None, "previous_file_path": None}


def export_dxf_file(
    scene: CanvasScene,
    project_manager: ProjectManager,
    file_path: str | None,
) -> dict[str, Any]:
    """Export the plan to DXF — same pipeline as File > Export as DXF."""
    resolved = resolve_export_path(
        file_path,
        default_filename=project_manager.file_stem + ".dxf",
        suffix=".dxf",
        project_manager=project_manager,
    )
    DxfExportService.export(scene, resolved)
    return {"file_path": str(resolved), "format": "dxf", "row_count": None, "previous_file_path": None}


def export_csv_file(
    scene: CanvasScene,
    project_manager: ProjectManager,
    soil_service: SoilService,
    kind: CsvKind,
    file_path: str | None,
) -> dict[str, Any]:
    """Export a CSV — shopping list, garden-wide harvest totals, or the plant list.

    Same underlying data + writer as the shopping-list dialog's CSV export, the
    Harvest dashboard's CSV export and File > Export Plant List as CSV (trees, shrubs
    and perennials, with their species data), respectively. The plant list does not
    draw the plan, so unlike the other exports it needs no sun-map wait.
    """
    if kind == "shopping_list":
        default_filename = project_manager.file_stem + "_shopping_list.csv"
    elif kind == "harvest":
        default_filename = project_manager.file_stem + "_harvest.csv"
    elif kind == "plant_list":
        default_filename = project_manager.file_stem + "_plants.csv"
    else:
        raise ValueError(f"Unknown csv kind: {kind!r}")

    resolved = resolve_export_path(
        file_path,
        default_filename=default_filename,
        suffix=".csv",
        project_manager=project_manager,
    )
    if kind == "shopping_list":
        # The rows ticked "Have" (already owned) are left out, as the dialog's export
        # leaves them out and as set_shopping_item says (#826 group B).
        items = [
            item
            for item in ShoppingListService(scene, soil_service, project_manager).build()
            if not project_manager.is_shopping_item_excluded(item.id)
        ]
        row_count = ExportService.export_shopping_list_to_csv(items, resolved)
    elif kind == "plant_list":
        row_count = ExportService.export_plant_list_to_csv(
            scene, resolved, include_species_data=True
        )
    else:
        row_count = ExportService.export_harvest_to_csv(project_manager.harvest_logs, resolved)
    return {
        "file_path": str(resolved),
        "format": "csv",
        "row_count": row_count,
        "previous_file_path": None,
    }


def export_shopping_list_pdf_file(
    scene: CanvasScene,
    project_manager: ProjectManager,
    soil_service: SoilService,
    file_path: str | None,
) -> dict[str, Any]:
    """Export the shopping list (excluding rows ticked 'Have') to a PDF file (#1172)."""
    default_filename = project_manager.file_stem + "_shopping_list.pdf"
    resolved = resolve_export_path(
        file_path,
        default_filename=default_filename,
        suffix=".pdf",
        project_manager=project_manager,
    )
    items = [
        item
        for item in ShoppingListService(scene, soil_service, project_manager).build()
        if not project_manager.is_shopping_item_excluded(item.id)
    ]
    PdfReportService.export_shopping_list_to_pdf(items, resolved)
    return {
        "file_path": str(resolved),
        "format": "pdf",
        "row_count": len(items),
        "previous_file_path": None,
    }
