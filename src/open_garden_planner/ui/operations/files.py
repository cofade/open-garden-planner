"""File operations (US-D1.4, #365, #813, #823): save, export, import, print, new and open.

The file writes (``save_plan`` and the three exports) write a file to disk and do
not change the plan, so they push no undo step; ``new_plan`` and ``open_plan``
replace the open document, which resets the undo stack. All six are therefore
declared not undoable. ``export_pdf`` paints the sun map, so it runs behind the
sun-map export gate (``waits_for_sun_map``).

The unsaved-changes guard of ``new_plan``/``open_plan`` lives in the body, not in a
dialog: the GUI asks the user; an operation takes the answer as ``force``.

#823 adds the rest of the File menu: the PNG and SVG pictures, the plant-list CSV and the
PDF's options, the DXF import (ONE undo step: the layers it brings and its objects), the
print job (no preview window), the templates and the recent list. Every path an agent
passes goes through ``resolve_export_path`` (the one resolver of the exports); a
template to open goes through ``validate_open_plan``.
"""

from __future__ import annotations

import logging
import math
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, TypeVar

from PyQt6.QtPrintSupport import QPrinter, QPrinterInfo

from open_garden_planner.core.operations import AGENT_CALL, OperationRefused, operation
from open_garden_planner.services.agent.exports import (
    ExportRefused,
    export_csv_file,
    export_dxf_file,
    export_pdf_file,
    export_png_file,
    export_shopping_list_pdf_file,
    export_svg_file,
    resolve_export_path,
    resolve_input_path,
    resolve_plan_relative,
    save_plan_file,
    validate_open_plan,
)

if TYPE_CHECKING:
    from open_garden_planner.ui.operations.context import OpContext

T = TypeVar("T")

#: Why a file write pushes no undo step.
FILE_REASON = "It writes a file to disk and does not change the plan."
#: Why replacing the document pushes no undo step.
DOCUMENT_REASON = "It replaces the open document, which resets the undo stack."
#: Why a print job pushes no undo step.
PRINT_REASON = "It sends a job to a printer and does not change the plan."
#: Why the recent list pushes no undo step.
RECENT_REASON = "The recent list is an app-wide setting, not part of the plan."
#: Why a save pushes no undo step, including its one plan-data change (owner decision
#: 2026-12-02 on #1177 P2 #12, ADR-084): the save path prunes stale shopping-list prices.
SAVE_REASON = (
    "It writes the plan to disk. The save path also prunes stale shopping-list prices "
    "as maintenance; that is the one plan-data change a save makes, and it has no undo "
    "step (ADR-084)."
)

#: The years File > New Project offers for a garden year.
GARDEN_YEAR_RANGE = (2000, 2100)
#: The scale factors the DXF import dialog offers (DXF units to centimetres).
DXF_SCALE_RANGE = (0.001, 10000.0)
#: The print scales (the Print Options dialog's presets); 0 is "fit to page".
PRINT_SCALES = (0, 20, 50, 100, 200, 500)
#: The longest template name ``save_plan_as_template`` takes.
MAX_TEMPLATE_NAME = 80
_BAD_NAME_CHARS = frozenset('/\\:*?"<>|')


def _writing(call: Callable[[], T]) -> T:
    """Run a file writer; a request it refuses (a bound, a missing folder) is an ``OperationRefused``."""
    try:
        return call()
    except ExportRefused as error:
        raise OperationRefused(error.code, str(error)) from None


@operation(domain="files", effect="file", gate="write_token",
           undo="not_undoable", reason=SAVE_REASON)
def save_plan(ctx: OpContext, *, file_path: str | None) -> dict[str, Any]:
    """Save the live plan to its ``.ogp`` file, or to ``file_path`` (Save As).

    File > Save and Save As run it too (#826 group B): ``ProjectManager.save`` gives every
    file the ``.ogp`` suffix, so the dialog's name and the agent's are treated alike.

    Saving also prunes stale shopping-list prices as maintenance (owner decision
    2026-12-02 on #1177 P2 #12, ADR-084). It is the one plan-data change a save makes,
    and it pushes no undo step."""
    try:
        result = _writing(lambda: save_plan_file(
            ctx.scene, ctx.project_manager, ctx.soil_service, file_path))
    except OSError as error:
        raise OperationRefused(
            "write_failed", f"Could not write the plan file: {error}"
        ) from error
    # The same end of a showcase the menu's Save has (#795): a saved example copy
    # is the user's plan, whoever saved it. The file is written by now, so an error
    # here (a clock listener's) is not a failed save: it is logged, the save is
    # reported as done, and File > Save still clears the autosave (#826 group B).
    try:
        ctx.end_showcase_after_save(Path(result["file_path"]))
    except Exception:  # never turn a written file into a failed save
        logging.getLogger(__name__).exception("Ending the showcase after a save failed")
    return result


@operation(domain="files", effect="plan_write", gate="write_token",
           undo="not_undoable", reason=DOCUMENT_REASON)
def new_plan(
    ctx: OpContext,
    *,
    width_cm: float | None = None,
    height_cm: float | None = None,
    force: bool = False,
    garden_year: int | None = None,
) -> dict[str, Any]:
    """Main-thread body of ``new_plan``.

    Reuses ``_new_project_document`` — the same method File > New runs
    after its dialog, so there is exactly one new-document path. ``garden_year``
    is the dialog's optional year field (#823).
    """
    from open_garden_planner.services.agent.exports import validate_new_plan

    if garden_year is not None:
        low, high = GARDEN_YEAR_RANGE
        if isinstance(garden_year, bool) or not isinstance(garden_year, int) \
                or not low <= garden_year <= high:
            raise OperationRefused(
                "garden_year_out_of_range",
                f"garden_year must be a whole year between {low} and {high}; "
                f"got {garden_year!r}. Omit it to start without a season.",
            )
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
    ctx.new_document(width_cm=plan_width, height_cm=plan_height, garden_year=garden_year)
    return {
        "file_path": None,
        "width_cm": plan_width,
        "height_cm": plan_height,
        "was_dirty": was_dirty,
    }


@operation(domain="files", effect="plan_write", gate="write_token",
           undo="not_undoable", reason=DOCUMENT_REASON)
def open_plan(
    ctx: OpContext, *, file_path: str, force: bool = False, any_suffix: bool = False
) -> dict[str, Any]:
    """Main-thread body of ``open_plan``.

    ``any_suffix`` is File > Open's (GUI-only; the agent's tool never passes it): its
    dialog offers All Files, and the window opens whatever the user picked (#826 group
    B). Every GUI entry (File > Open, Open Recent, the Welcome dialog, the Season
    Manager) runs this body after its own question about unsaved changes, as ``force``.

    Path handling deliberately mirrors ``save_plan`` and NOT a sandbox:
    this server is loopback-only (ADR-033), so a local MCP client already
    has the same filesystem access as the OS user account. Inventing a
    stricter rule here than the export tools enforce would be a policy the
    rest of the surface does not hold. What IS enforced is the part that
    prevents a silent surprise: a relative path is taken from the open plan's
    folder (never the process's working folder, #1175), and the file must
    exist and carry the ``.ogp`` suffix.

    ``any_suffix`` is GUI-only: ``core.operations.GUI_ONLY_KWARGS`` lists it and gate G4 fails
    a tool that passes one.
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

    try:
        resolved = validate_open_plan(
            file_path, project_manager=ctx.project_manager, any_suffix=any_suffix
        )
    except ValueError as error:
        raise OperationRefused(
            getattr(error, "code", "bad_plan_path"), str(error)
        ) from None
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
    """Render the full garden PDF report, with the options of File > Export PDF Report.

    ``project_name`` (the dialog's name field) and ``progress_callback`` (its progress
    bar) are the GUI's; the tool leaves them out.

    ``project_name``, ``progress_callback`` are GUI-only: ``core.operations.GUI_ONLY_KWARGS``
    lists them and gate G4 fails a tool that passes one.
    """
    return _writing(lambda: export_pdf_file(
        ctx.scene, ctx.project_manager, file_path, paper_size, orientation,
        include_cover=include_cover, include_overview=include_overview,
        include_bed_details=include_bed_details, include_plant_list=include_plant_list,
        include_garden_notes=include_garden_notes,
        include_harvest_summary=include_harvest_summary, include_legend=include_legend,
        author=author, project_name=project_name, progress_callback=progress_callback,
    ))


@operation(domain="files", effect="file", gate="write_token",
           undo="not_undoable", reason=FILE_REASON, timeout_s=30.0)
def export_dxf(ctx: OpContext, *, file_path: str | None) -> dict[str, Any]:
    """Export the plan to a DXF drawing."""
    # A missing folder is an ExportRefused (bad_path): an OperationRefused with that code.
    return _writing(lambda: export_dxf_file(ctx.scene, ctx.project_manager, file_path))


@operation(domain="files", effect="file", gate="write_token",
           undo="not_undoable", reason=FILE_REASON)
def export_csv(
    ctx: OpContext,
    *,
    kind: Literal["shopping_list", "harvest", "plant_list"],
    file_path: str | None,
) -> dict[str, Any]:
    """Export a CSV: the shopping list, the harvest totals or the plant list."""
    return _writing(lambda: export_csv_file(
        ctx.scene, ctx.project_manager, ctx.soil_service, kind, file_path
    ))


@operation(domain="files", effect="file", gate="write_token",
           undo="not_undoable", reason=FILE_REASON)
def export_shopping_list_pdf(
    ctx: OpContext,
    *,
    file_path: str | None = None,
) -> dict[str, Any]:
    """Export the shopping list (excluding 'Have' rows) as a formatted PDF (#1172)."""
    return _writing(lambda: export_shopping_list_pdf_file(
        ctx.scene, ctx.project_manager, ctx.soil_service, file_path
    ))


# ---------------------------------------------------------------------------
# Pictures of the plan (#823): File > Export as PNG / SVG
# ---------------------------------------------------------------------------


@operation(domain="files", effect="file", gate="write_token",
           undo="not_undoable", reason=FILE_REASON, waits_for_sun_map=True)
def export_png(
    ctx: OpContext, *, file_path: str | None, dpi: int, output_width_cm: float
) -> dict[str, Any]:
    """Draw the plan to a PNG file: ``dpi`` 72 to 600, ``output_width_cm`` 1 to 500."""
    return _writing(lambda: export_png_file(
        ctx.scene, ctx.project_manager, file_path, dpi, output_width_cm
    ))


@operation(domain="files", effect="file", gate="write_token",
           undo="not_undoable", reason=FILE_REASON, waits_for_sun_map=True)
def export_svg(
    ctx: OpContext, *, file_path: str | None, output_width_cm: float
) -> dict[str, Any]:
    """Draw the plan to an SVG file (the plan's name as its title)."""
    return _writing(lambda: export_svg_file(
        ctx.scene, ctx.project_manager, file_path, output_width_cm
    ))


# ---------------------------------------------------------------------------
# DXF import (#823): File > Import DXF
# ---------------------------------------------------------------------------


def _dxf_input(ctx: OpContext, file_path: Any) -> Path:
    """The DXF file ``file_path`` names, or a refusal.

    ``resolve_input_path``: a relative path is looked up in the plan's folder (where the
    GUI's dialogs open), ``~`` is expanded, the name is used as given (File > Import DXF
    offers All Files too; the parser refuses what is not a drawing), and the file must
    exist.
    """
    if not isinstance(file_path, str) or not file_path.strip():
        raise OperationRefused("path_required", "A DXF file path is required.")
    try:
        return resolve_input_path(file_path, project_manager=ctx.project_manager)
    except ExportRefused as error:
        if error.code == "network_path":
            raise OperationRefused(error.code, str(error)) from None
        path = resolve_plan_relative(file_path.strip(), project_manager=ctx.project_manager)
        if error.code == "not_a_file":
            raise OperationRefused(
                "not_a_file",
                f"{path} is a folder, not a DXF file. Pass the full path of an existing "
                ".dxf file.",
            ) from None
        raise OperationRefused(
            "no_such_file",
            f"No such DXF file: {path}. Pass the full path of an existing .dxf file.",
        ) from None


def _dxf_layer_names(path: Path) -> list[str]:
    """The layers of an (untrusted) DXF file; anything the parser chokes on is a refusal."""
    from open_garden_planner.services.dxf_service import DxfImportService

    try:
        return DxfImportService.get_dxf_layers(path)
    except Exception as error:  # untrusted input: any parser failure is a refusal
        raise OperationRefused(
            "unreadable_dxf",
            f"{path.name} could not be read as a DXF file ({type(error).__name__}). "
            "Check that it is an ASCII or binary DXF drawing.",
        ) from None


@operation(domain="files", effect="read", gate="write_token", timeout_s=30.0)
def list_dxf_layers(ctx: OpContext, *, file_path: str) -> dict[str, Any]:
    """The layer names a DXF file holds (what File > Import DXF lists as tick boxes)."""
    path = _dxf_input(ctx, file_path)
    return {"file_path": str(path), "layers": _dxf_layer_names(path)}


@operation(domain="files", effect="plan_write", gate="write_token", timeout_s=60.0)
def import_dxf(
    ctx: OpContext,
    *,
    file_path: str,
    scale_factor: float = 1.0,
    layers: list[str] | None = None,
) -> dict[str, Any]:
    """Import a DXF drawing as ONE undo step: the layers it brings and its objects.

    Everything is checked and parsed before the plan is touched; the parse leaves the
    scene alone (``DxfImportService`` hands back detached items and the layers they
    need), so a refusal leaves no layer behind and undo takes all of it away.
    """
    from open_garden_planner.core.commands import (
        AddImportedLayersCommand,
        CompoundCommand,
        CreateItemsCommand,
    )
    from open_garden_planner.services.dxf_service import DxfImportService

    low, high = DXF_SCALE_RANGE
    if isinstance(scale_factor, bool) or not isinstance(scale_factor, (int, float)) \
            or not (math.isfinite(scale_factor) and low <= scale_factor <= high):
        raise OperationRefused(
            "scale_out_of_range",
            f"scale_factor must lie between {low:g} and {high:g} (DXF units to "
            f"centimetres: 0.1 for a drawing in millimetres, 100 for metres); "
            f"got {scale_factor!r}.",
        )
    if layers is not None and (
        not isinstance(layers, list) or not all(isinstance(name, str) for name in layers)
    ):
        raise OperationRefused(
            "not_a_list", "layers must be a list of layer names (from list_dxf_layers)."
        )
    if layers is not None and not layers:
        raise OperationRefused(
            "no_layers_selected",
            "layers is empty, so nothing would be imported. Omit layers to import every "
            "layer, or name the layers from list_dxf_layers.",
        )
    path = _dxf_input(ctx, file_path)
    if layers is not None:
        available = _dxf_layer_names(path)
        missing = [name for name in layers if name not in available]
        if missing:
            raise OperationRefused(
                "unknown_layer",
                f"The DXF file has no layer {missing[0]!r}. Its layers are: "
                f"{', '.join(available) or '(none)'}.",
            )
    try:
        result = DxfImportService.import_file(
            ctx.scene, path, scale_factor=float(scale_factor), selected_layers=layers
        )
    except Exception as error:  # untrusted input: any parser failure is a refusal
        raise OperationRefused(
            "unreadable_dxf",
            f"{path.name} could not be imported ({type(error).__name__}). Check that it "
            "is a valid DXF drawing.",
        ) from None
    if not result.items:
        skipped = ", ".join(result.skipped_types)
        raise OperationRefused(
            "nothing_importable",
            "No supported entities found"
            + (" in the selected layers" if layers is not None else " in the file")
            + (f" (skipped: {skipped})" if skipped else "")
            + ". The importer reads lines, polylines, circles, arcs, ellipses and splines.",
        )
    create = CreateItemsCommand(ctx.scene, result.items, "DXF import")
    cmd = create if not result.new_layers else CompoundCommand(
        [AddImportedLayersCommand(ctx.scene, result.new_layers), create],
        description=create.description,
        english_description=create.english_description,
    )
    ctx.command_manager.execute(cmd)
    return {
        "file_path": str(path),
        "created_count": len(result.items),
        "item_ids": [str(item.item_id) for item in result.items if hasattr(item, "item_id")],
        "layers_created": [layer.name for layer in result.new_layers],
        "skipped_count": result.skipped_count,
        "skipped_types": list(result.skipped_types),
        "undo_description": cmd.english_description,
    }


# ---------------------------------------------------------------------------
# Printing (#823): File > Print
# ---------------------------------------------------------------------------


def open_printer(printer_name: str | None) -> QPrinter:
    """A ``QPrinter`` for the named printer, or the system default; refuse when there is none.

    The one place a real device is asked for: tests replace this function with one that
    returns a printer writing a PDF file, so no test ever reaches a physical printer.
    """
    available = QPrinterInfo.availablePrinters()
    if printer_name is None:
        default = QPrinterInfo.defaultPrinter()
        if default.isNull():
            raise OperationRefused(
                "no_printer",
                "The system has no default printer. Call list_printers; pass printer_name "
                "if it lists one, otherwise install a printer.",
            )
        return QPrinter(default, QPrinter.PrinterMode.HighResolution)
    for info in available:
        if info.printerName() == printer_name:
            return QPrinter(info, QPrinter.PrinterMode.HighResolution)
    names = ", ".join(info.printerName() for info in available) or "(none installed)"
    raise OperationRefused(
        "unknown_printer",
        f"No printer named {printer_name!r}. The printers are: {names}. "
        "Use a name from list_printers, or omit printer_name for the default printer.",
    )


@operation(domain="files", effect="read", gate="write_token")
def list_printers(ctx: OpContext) -> dict[str, Any]:
    """The printers the system offers and which one is the default."""
    del ctx
    default = QPrinterInfo.defaultPrinterName() or None
    printers = [
        {
            "name": info.printerName(),
            "is_default": info.printerName() == default,
            "description": info.description(),
        }
        for info in QPrinterInfo.availablePrinters()
    ]
    return {"printers": printers, "default_printer": default}


@operation(domain="files", effect="file", gate="write_token", undo="not_undoable",
           reason=PRINT_REASON, waits_for_sun_map=True)
def print_plan(
    ctx: OpContext,
    *,
    printer_name: str | None = None,
    scale_denominator: int = 0,
    include_grid: bool | None = None,
    include_labels: bool | None = None,
    include_legend: bool = True,
) -> dict[str, Any]:
    """Print the plan on a printer with no preview window.

    The GUI's File > Print shows the options dialog and the preview first; this runs the
    paint routine the preview itself runs (``GardenPrintManager.print_to``). The grid and
    the labels default to what the canvas shows now, as the dialog's tick boxes do.
    """
    from PyQt6.QtGui import QPageLayout

    from open_garden_planner.ui.dialogs.print_dialog import (
        LEGEND_HEIGHT_MM,
        GardenPrintManager,
        default_page_layout,
        tile_grid,
    )

    if isinstance(scale_denominator, bool) or scale_denominator not in PRINT_SCALES:
        raise OperationRefused(
            "scale_not_offered",
            "scale_denominator must be 0 (fit to page) or one of "
            f"{', '.join(str(n) for n in PRINT_SCALES[1:])} (a 1:N scale); "
            f"got {scale_denominator!r}.",
        )
    grid = ctx.view.grid_visible if include_grid is None else bool(include_grid)
    labels = ctx.scene.labels_enabled if include_labels is None else bool(include_labels)
    legend = bool(include_legend)
    printer = open_printer(printer_name)
    printer.setPageLayout(default_page_layout())
    scene = ctx.scene
    if scale_denominator == 0:
        pages = 1
    else:
        paint = printer.pageLayout().paintRect(QPageLayout.Unit.Millimeter)
        cols, rows = tile_grid(
            float(scene.width_cm), float(scene.height_cm), scale_denominator,
            paint.width(), paint.height() - (LEGEND_HEIGHT_MM if legend else 0),
        )
        pages = cols * rows
    manager = GardenPrintManager(
        scene,
        project_name=ctx.project_manager.display_name,
        grid_size_cm=ctx.view.grid_size,
    )
    manager.configure(
        scale_denominator=scale_denominator,
        include_grid=grid,
        include_labels=labels,
        include_legend=legend,
    )
    try:
        manager.print_to(printer)
    except RuntimeError as error:
        raise OperationRefused("printer_failed", str(error)) from None
    return {
        "printer_name": printer.printerName() or printer_name or "",
        "scale_denominator": scale_denominator,
        "page_count": pages,
        "include_grid": grid,
        "include_labels": labels,
        "include_legend": legend,
    }


# ---------------------------------------------------------------------------
# Templates (#823): File > New from example / template, Save as template
# ---------------------------------------------------------------------------


@operation(domain="files", effect="read", gate="write_token")
def list_plan_templates(ctx: OpContext) -> dict[str, Any]:
    """The bundled examples and the owner's own templates (``new_plan_from_template`` opens one)."""
    del ctx
    from open_garden_planner.config.settings import active_language
    from open_garden_planner.services.example_library import (
        bundled_examples,
        existing_user_templates_dir,
    )

    bundled = [(entry, "example") for entry in bundled_examples(active_language())]
    user_dir = existing_user_templates_dir()
    own = [] if user_dir is None else [
        (_user_entry(path), "user")
        for path in sorted(user_dir.glob("*.ogp")) if path.is_file()
    ]
    return {
        "templates": [
            {
                "name": entry.name,
                "kind": kind,
                "path": str(entry.path),
                "description": entry.description,
                "tags": list(entry.tags),
            }
            for entry, kind in [*bundled, *own]
        ]
    }


def _user_entry(path: Path) -> Any:
    from open_garden_planner.services.example_library import ExampleEntry

    return ExampleEntry(path, path.stem)


def _template_target(ctx: OpContext, name: str | None, file_path: str | None) -> Path:
    """Where a template goes: the user templates folder under ``name``, or ``file_path``."""
    from open_garden_planner.services.example_library import ensure_user_templates_dir

    if (name is None) == (file_path is None):
        raise OperationRefused(
            "name_or_path",
            "Pass exactly one of name (a template in the app's templates folder, which "
            "File > New from template... lists) or file_path (any .ogp file).",
        )
    if file_path is not None:
        return _writing(lambda: resolve_export_path(
            file_path, suffix=".ogp", project_manager=ctx.project_manager
        ))
    assert name is not None
    text = name.strip() if isinstance(name, str) else ""
    bad = (
        not text
        or len(text) > MAX_TEMPLATE_NAME
        or text in {".", ".."}
        or text.endswith(".")
        or any(ch in _BAD_NAME_CHARS or ord(ch) < 32 for ch in text)
    )
    if bad:
        raise OperationRefused(
            "bad_template_name",
            f"A template name is 1 to {MAX_TEMPLATE_NAME} characters with no path "
            "separators and none of : * ? \" < > |. To choose a folder, pass file_path "
            "instead.",
        )
    try:
        templates_dir = ensure_user_templates_dir()
    except OSError as error:
        raise OperationRefused(
            "write_failed", f"The template folder could not be created: {error}"
        ) from error
    return templates_dir / f"{text}.ogp"


@operation(domain="files", effect="file", gate="write_token",
           undo="not_undoable", reason=FILE_REASON)
def save_plan_as_template(
    ctx: OpContext, *, name: str | None = None, file_path: str | None = None
) -> dict[str, Any]:
    """Write the plan as a template (File > Save as template): portable, personal data left out.

    ``ProjectManager.save_template`` changes neither the open file, nor the changed
    state, nor the recent list.
    """
    target = _template_target(ctx, name, file_path)
    if AGENT_CALL.get():
        current = ctx.project_manager.current_file
        if current is not None:
            from open_garden_planner.services.agent.paths import PathRefused, check_agent_path

            # is_forbidden_template_target resolves the current plan for a same-file
            # comparison; an agent must not make that probe when the plan is on another
            # computer (#1175 review).
            try:
                check_agent_path(str(current))
            except PathRefused as refused:
                raise OperationRefused(refused.code, str(refused)) from None
    # The target rule is asked first, by itself: every other failure of the write (a
    # plan that does not validate, a value JSON cannot hold, a disk error) is its own
    # refusal, never "choose another file".
    if ctx.project_manager.is_forbidden_template_target(target):
        raise OperationRefused(
            "template_target",
            "Choose a template file outside the open plan's own file and outside the "
            "bundled examples.",
        )
    try:
        ctx.project_manager.save_template(ctx.scene, target)
    except Exception as error:  # a write or serialisation failure: reported, never raised into Qt
        raise OperationRefused(
            "write_failed", f"The template could not be written: {error}"
        ) from error
    return {
        "file_path": str(target.with_suffix(".ogp")),
        "format": "ogp",
        "row_count": None,
        "previous_file_path": None,
    }


@operation(domain="files", effect="plan_write", gate="write_token",
           undo="not_undoable", reason=DOCUMENT_REASON)
def new_plan_from_template(ctx: OpContext, *, file_path: str, force: bool = False) -> dict[str, Any]:
    """Replace the open plan with an untitled copy of a template or bundled example.

    The body of File > New from example / New from template: the same
    ``_load_project_file(path, as_template=True)``. The new plan has no file name,
    counts as changed and is not added to the recent list, so ``save_plan`` needs a path.
    """
    ctx.flush_pending_panel_edits()
    try:
        # The one input rule (#1175): a relative path joins the plan's folder, then
        # the plan checks (exists, .ogp, a file) with the text open_plan has too.
        resolved = validate_open_plan(
            file_path if isinstance(file_path, str) else "",
            project_manager=ctx.project_manager,
        )
    except ValueError as error:
        raise OperationRefused(
            getattr(error, "code", "bad_template_path"), str(error)
        ) from None
    if ctx.project_manager.is_dirty and not force:
        raise OperationRefused(
            "unsaved_changes",
            "The open plan has unsaved changes. Re-run with force=true to discard them "
            "and start from the template, or save it first with save_plan. (The GUI asks "
            "the user at this point; an agent cannot, so it must be told.)",
        )
    was_dirty = bool(ctx.project_manager.is_dirty)
    try:
        ctx.load_project_file(str(resolved), as_template=True)
    except Exception as error:
        raise OperationRefused(
            "not_a_plan",
            f"{resolved.name} could not be opened as a plan ({error}). Pick a .ogp file "
            "from list_plan_templates.",
        ) from error
    current = ctx.project_manager.current_file
    return {
        "file_path": str(current) if current is not None else None,
        "opened_as_copy": current is None,
        "width_cm": ctx.scene.width_cm,
        "height_cm": ctx.scene.height_cm,
        "was_dirty": was_dirty,
    }


# ---------------------------------------------------------------------------
# The recent list (#823): File > Open Recent
# ---------------------------------------------------------------------------


@operation(domain="files", effect="read", gate="write_token")
def list_recent_plans(ctx: OpContext) -> dict[str, Any]:
    """The plans File > Open Recent lists, most recent first, and whether each file is still there."""
    del ctx
    from open_garden_planner.config.settings import get_settings

    return {
        "plans": [
            {"file_path": text, "name": Path(text).stem, "exists": Path(text).exists()}
            for text in get_settings().recent_files
        ]
    }


@operation(domain="files", effect="app_data", gate="write_token",
           undo="not_undoable", reason=RECENT_REASON)
def clear_recent_plans(ctx: OpContext) -> dict[str, Any]:
    """Empty File > Open Recent (a settings change; the plan files stay where they are)."""
    del ctx
    from open_garden_planner.config.settings import get_settings

    settings = get_settings()
    count = len(settings.recent_files)
    if count == 0:
        raise OperationRefused("already_empty", "The recent list is already empty.")
    settings.clear_recent_files()
    return {"cleared_count": count}


# ---------------------------------------------------------------------------
# The GUI's text for a refusal: the File menu never shows an agent's text
# ---------------------------------------------------------------------------

#: The refusal codes a File-menu handler can meet (the dialogs check the rest first).
GUI_CODES = frozenset({
    "garden_year_out_of_range", "bad_path", "width_out_of_range", "dpi_out_of_range",
    "too_many_pixels", "path_required", "no_such_file", "not_a_file", "unreadable_dxf",
    "nothing_importable", "no_layers_selected", "unknown_layer", "scale_out_of_range",
    "template_target", "write_failed", "bad_template_path", "not_a_plan",
    "unsaved_changes", "bad_plan_path", "no_file",
})


def refusal_messages() -> dict[str, str]:
    """The translated text for each refusal code a File-menu handler meets, plus the
    shared codes (a plain ``ValueError`` from a check is ``NO_CODE``)."""
    from PyQt6.QtCore import QCoreApplication

    from open_garden_planner.core.tools.refusal_messages import common_messages

    translate = QCoreApplication.translate
    nothing = translate("FileActions", "No supported entities found in the selected layers.")
    return {
        **common_messages(),
        "garden_year_out_of_range": translate(
            "FileActions", "The garden year must be between {low} and {high}"
        ).format(low=GARDEN_YEAR_RANGE[0], high=GARDEN_YEAR_RANGE[1]),
        "bad_path": translate("FileActions", "The folder does not exist"),
        "width_out_of_range": translate(
            "FileActions", "The output width is outside the range the export allows"
        ),
        "dpi_out_of_range": translate(
            "FileActions", "The resolution is outside the range the export allows"
        ),
        "too_many_pixels": translate(
            "FileActions",
            "The picture would be too large to draw; lower the resolution or the width",
        ),
        "path_required": translate("FileActions", "No file was chosen"),
        "no_such_file": translate("FileActions", "The file no longer exists"),
        "not_a_file": translate("FileActions", "That is a folder, not a file"),
        "unreadable_dxf": translate("FileActions", "The file could not be read as a DXF drawing"),
        "nothing_importable": nothing,
        "no_layers_selected": nothing,
        "unknown_layer": translate("FileActions", "A selected layer is not in the file"),
        "scale_out_of_range": translate(
            "FileActions", "The scale factor is outside the range the import allows"
        ),
        "template_target": translate(
            "ProjectManager",
            "Choose a template filename outside the current project and bundled examples.",
        ),
        "write_failed": translate("FileActions", "The file could not be written"),
        "bad_template_path": translate(
            "FileActions", "The file is not a garden plan (.ogp) or no longer exists"
        ),
        "not_a_plan": translate("FileActions", "The file could not be opened as a plan"),
        "bad_plan_path": translate(
            "FileActions", "The file is not a garden plan (.ogp) or no longer exists"
        ),
        "no_file": translate("FileActions", "The plan has no file yet; use Save As"),
        "unsaved_changes": translate("FileActions", "The open plan has unsaved changes"),
    }
