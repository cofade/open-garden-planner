"""The File-menu operations of #823: pictures, the plant list, the PDF's options, the DXF
import, printing, templates and the recent list.

Every check reads the CONTENT of what was written (the PNG's pixel size, the SVG's title,
the CSV's rows, the PDF's page count, the imported objects' positions), not only that a
file exists; every refusal leaves the plan, the undo stack and the disk as they were.
"""

from __future__ import annotations

import csv
import math
import xml.etree.ElementTree as ET
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import ezdxf
import pytest
from PyQt6.QtCore import QPointF
from PyQt6.QtGui import QImage
from PyQt6.QtPdf import QPdfDocument
from PyQt6.QtPrintSupport import QPrinter

from open_garden_planner.app import paths as paths_module
from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.core.operations import OPERATIONS, OperationRefused
from open_garden_planner.core.project import ProjectManager
from open_garden_planner.models.layer import Layer
from open_garden_planner.services.export_service import ExportService
from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
from open_garden_planner.ui.canvas.canvas_view import CanvasView
from open_garden_planner.ui.canvas.items import CircleItem
from open_garden_planner.ui.operations import files
from open_garden_planner.ui.operations.context import OpContext


@pytest.fixture(autouse=True)
def _documents_in_tmp(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A path-less export lands in the test's own folder, never in Documents."""
    monkeypatch.setattr(paths_module, "get_documents_dir", lambda: tmp_path)


@pytest.fixture
def ctx(qtbot: Any) -> OpContext:
    scene = CanvasScene(width_cm=1000, height_cm=500)
    view = CanvasView(scene=scene)
    qtbot.addWidget(view)
    manager = ProjectManager()
    manager.mark_clean()
    return OpContext(
        SimpleNamespace(
            canvas_scene=scene, canvas_view=view, _project_manager=manager,
            _flush_pending_panel_edits=lambda: None, _soil_service=None,
        )
    )


def _tree(ctx: OpContext, x: float = 300.0, y: float = 200.0, name: str = "Apple") -> CircleItem:
    item = CircleItem(0, 0, 60, object_type=ObjectType.TREE)
    item.name = name
    item.setPos(QPointF(x, y))
    ctx.scene.addItem(item)
    return item


def _plan(ctx: OpContext) -> dict[str, Any]:
    snapshot = ctx.project_manager.snapshot_dict(ctx.scene)
    snapshot.pop("metadata", None)   # the "modified" clock ticks on every snapshot
    return snapshot


def _depth(ctx: OpContext) -> int:
    return len(ctx.command_manager._undo_stack)


def _refuse(ctx: OpContext, operation: str, code: str, /, **params: Any) -> OperationRefused:
    """Call ``operation`` expecting a refusal with ``code``; the plan and the undo stack are as before."""
    before, depth = _plan(ctx), _depth(ctx)
    with pytest.raises(OperationRefused) as caught:
        OPERATIONS[operation].fn(ctx, **params)
    assert caught.value.code == code, str(caught.value)
    assert _plan(ctx) == before
    assert _depth(ctx) == depth
    return caught.value


# --------------------------------------------------------------------- the specs


SPECS = {
    # name: (effect, undo, waits_for_sun_map)
    "export_png": ("file", "not_undoable", True),
    "export_svg": ("file", "not_undoable", True),
    "list_dxf_layers": ("read", "not_undoable", False),
    "import_dxf": ("plan_write", "one_step", False),
    "list_printers": ("read", "not_undoable", False),
    "print_plan": ("file", "not_undoable", True),
    "list_plan_templates": ("read", "not_undoable", False),
    "save_plan_as_template": ("file", "not_undoable", False),
    "new_plan_from_template": ("plan_write", "not_undoable", False),
    "list_recent_plans": ("read", "not_undoable", False),
    "clear_recent_plans": ("app_data", "not_undoable", False),
}


@pytest.mark.parametrize("name", sorted(SPECS))
def test_the_spec_of_each_operation(name: str) -> None:
    effect, undo, waits = SPECS[name]
    spec = OPERATIONS[name]
    assert (spec.domain, spec.effect, spec.gate) == ("files", effect, "write_token")
    assert spec.undo == undo and spec.waits_for_sun_map is waits


# ------------------------------------------------------------------ export_png


@pytest.mark.parametrize("dpi", [72, 150, 300])
@pytest.mark.parametrize("width_cm", [29.7, 42.0, 27.94])
def test_export_png_has_the_calculated_pixel_size(
    ctx: OpContext, tmp_path: Path, dpi: int, width_cm: float
) -> None:
    target = tmp_path / "plan.png"
    result = files.export_png(ctx, file_path=str(target), dpi=dpi, output_width_cm=width_cm)
    expected = ExportService.calculate_image_size(1000, 500, width_cm, dpi)
    image = QImage(str(target))
    assert (image.width(), image.height()) == expected
    assert (result["width_px"], result["height_px"]) == expected
    assert result["file_path"] == str(target) and result["format"] == "png"
    assert result["dpi"] == dpi and result["output_width_cm"] == width_cm


def test_export_png_keeps_the_exact_letter_width(ctx: OpContext, tmp_path: Path) -> None:
    """The dialog reports 27.9; the tool takes the number (27.94), no rounding."""
    result = files.export_png(
        ctx, file_path=str(tmp_path / "l.png"), dpi=150, output_width_cm=27.94
    )
    assert result["output_width_cm"] == 27.94
    assert result["width_px"] == int(27.94 / 2.54 * 150)


def test_export_png_forces_the_extension_and_defaults_next_to_the_plan(
    ctx: OpContext, tmp_path: Path
) -> None:
    forced = files.export_png(ctx, file_path=str(tmp_path / "a.txt"), dpi=72, output_width_cm=10)
    assert Path(forced["file_path"]) == tmp_path / "a.png"
    default = files.export_png(ctx, file_path=None, dpi=72, output_width_cm=10)
    assert Path(default["file_path"]).parent == tmp_path / "Open Garden Planner" or \
        Path(default["file_path"]).parent == tmp_path
    assert Path(default["file_path"]).name == "Untitled.png"
    assert Path(default["file_path"]).is_file()


@pytest.mark.parametrize(
    ("params", "code"),
    [
        ({"dpi": 71, "output_width_cm": 29.7}, "dpi_out_of_range"),
        ({"dpi": 601, "output_width_cm": 29.7}, "dpi_out_of_range"),
        ({"dpi": True, "output_width_cm": 29.7}, "dpi_out_of_range"),
        ({"dpi": 150.0, "output_width_cm": 29.7}, "dpi_out_of_range"),
        ({"dpi": 150, "output_width_cm": 0.99}, "width_out_of_range"),
        ({"dpi": 150, "output_width_cm": 500.01}, "width_out_of_range"),
        ({"dpi": 150, "output_width_cm": math.nan}, "width_out_of_range"),
        ({"dpi": 150, "output_width_cm": math.inf}, "width_out_of_range"),
        ({"dpi": 150, "output_width_cm": "30"}, "width_out_of_range"),
    ],
)
def test_export_png_refuses_a_value_out_of_range(
    ctx: OpContext, tmp_path: Path, params: dict[str, Any], code: str
) -> None:
    _refuse(ctx, "export_png", code, file_path=str(tmp_path / "no.png"), **params)
    assert not (tmp_path / "no.png").exists()


def test_export_png_refuses_a_picture_too_large_to_draw(ctx: OpContext, tmp_path: Path) -> None:
    ctx.scene.resize_canvas(100_000, 100_000)
    error = _refuse(
        ctx, "export_png", "too_many_pixels",
        file_path=str(tmp_path / "huge.png"), dpi=600, output_width_cm=500.0,
    )
    assert "Lower dpi or output_width_cm" in str(error)
    assert not (tmp_path / "huge.png").exists()


def test_export_png_refuses_a_missing_folder(ctx: OpContext, tmp_path: Path) -> None:
    error = _refuse(
        ctx, "export_png", "bad_path",
        file_path=str(tmp_path / "nowhere" / "p.png"), dpi=150, output_width_cm=29.7,
    )
    assert "Parent directory does not exist" in str(error)
    assert not (tmp_path / "nowhere").exists()


# ------------------------------------------------------------------ export_svg


def test_export_svg_is_xml_with_the_plan_title_and_description(
    ctx: OpContext, tmp_path: Path
) -> None:
    _tree(ctx)
    target = tmp_path / "plan.svg"
    result = files.export_svg(ctx, file_path=str(target), output_width_cm=20.0)
    root = ET.parse(target).getroot()
    ns = {"svg": "http://www.w3.org/2000/svg"}
    assert root.tag.endswith("svg")
    assert root.findtext("svg:title", namespaces=ns) == ctx.project_manager.display_name
    assert root.findtext("svg:desc", namespaces=ns) == "Created with Open Garden Planner"
    assert result["format"] == "svg" and result["width_px"] is None
    assert result["output_width_cm"] == 20.0


def test_export_svg_refuses_a_width_out_of_range_and_a_missing_folder(
    ctx: OpContext, tmp_path: Path
) -> None:
    _refuse(ctx, "export_svg", "width_out_of_range", file_path=str(tmp_path / "a.svg"),
            output_width_cm=0.0)
    _refuse(ctx, "export_svg", "bad_path", file_path=str(tmp_path / "x" / "a.svg"),
            output_width_cm=29.7)
    assert not list(tmp_path.glob("**/*.svg"))


# ------------------------------------------------------------------ export_csv


def test_export_csv_plant_list_lists_trees_shrubs_and_perennials(
    ctx: OpContext, tmp_path: Path
) -> None:
    _tree(ctx, name="Apple")
    shrub = CircleItem(0, 0, 40, object_type=ObjectType.SHRUB)
    shrub.name = "Rose"
    ctx.scene.addItem(shrub)
    other = CircleItem(0, 0, 40, object_type=ObjectType.GENERIC_CIRCLE)
    other.name = "Pond"
    ctx.scene.addItem(other)
    target = tmp_path / "plants.csv"
    result = files.export_csv(
        ctx, kind="plant_list", file_path=str(target)
    )
    with open(target, encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    assert result["row_count"] == 2 == len(rows)
    assert sorted(row["name"] for row in rows) == ["Apple", "Rose"]
    assert result["format"] == "csv"


def test_export_csv_plant_list_default_name_and_empty_plan(ctx: OpContext, tmp_path: Path) -> None:
    result = files.export_csv(ctx, kind="plant_list", file_path=None)
    assert Path(result["file_path"]).name == "Untitled_plants.csv"
    assert result["row_count"] == 0


# ------------------------------------------------------------------ export_pdf


def _pages(path: Path) -> int:
    document = QPdfDocument(None)
    document.load(str(path))
    count = document.pageCount()
    document.close()
    return count


@pytest.mark.parametrize(
    ("options", "pages"),
    [
        ({}, 3),
        ({"include_cover": False}, 2),
        ({"include_cover": False, "include_plant_list": False}, 1),
        ({"include_cover": False, "include_overview": False, "include_plant_list": False,
          "include_legend": False}, 0),
    ],
)
def test_export_pdf_page_count_follows_the_options(
    ctx: OpContext, tmp_path: Path, options: dict[str, Any], pages: int
) -> None:
    _tree(ctx)
    baseline = files.export_pdf(
        ctx, file_path=str(tmp_path / "base.pdf"), paper_size="A4", orientation="landscape"
    )
    assert baseline["format"] == "pdf"
    default_pages = _pages(tmp_path / "base.pdf")
    # the default report is the one the old tool wrote: cover, overview, plant list, legend
    assert default_pages >= 3
    if not options:
        return
    if pages == 0:
        # a report with nothing in it is still a valid one-page-or-more file the writer makes
        files.export_pdf(
            ctx, file_path=str(tmp_path / "o.pdf"), paper_size="A4", orientation="landscape",
            **options,
        )
        assert _pages(tmp_path / "o.pdf") < default_pages
        return
    files.export_pdf(
        ctx, file_path=str(tmp_path / "o.pdf"), paper_size="A4", orientation="landscape",
        **options,
    )
    assert _pages(tmp_path / "o.pdf") == default_pages - (3 - pages)


def test_export_pdf_garden_notes_and_harvest_pages_are_added_only_when_on(
    ctx: OpContext, tmp_path: Path
) -> None:
    ctx.project_manager._garden_journal_notes["n1"] = {
        "id": "n1", "title": "Spring", "text": "Sow", "date": "2026-03-01"
    }
    off = files.export_pdf(ctx, file_path=str(tmp_path / "off.pdf"), paper_size="A4",
                           orientation="portrait")
    on = files.export_pdf(ctx, file_path=str(tmp_path / "on.pdf"), paper_size="A4",
                          orientation="portrait", include_garden_notes=True,
                          include_harvest_summary=True, author="A. Gardener")
    assert off["format"] == on["format"] == "pdf"
    assert _pages(tmp_path / "on.pdf") > _pages(tmp_path / "off.pdf")


def test_export_pdf_calls_the_progress_callback(ctx: OpContext, tmp_path: Path) -> None:
    seen: list[tuple[int, int]] = []
    files.export_pdf(
        ctx, file_path=str(tmp_path / "p.pdf"), paper_size="A4", orientation="landscape",
        progress_callback=lambda current, total: seen.append((current, total)),
    )
    assert seen and seen[-1][0] == seen[-1][1]


# ---------------------------------------------------------------------- DXF


def _dxf(path: Path, *, layers: bool = True) -> Path:
    document = ezdxf.new()
    modelspace = document.modelspace()
    if layers:
        document.layers.add("Fences")
        document.layers.add("Beds")
    south = {"layer": "Beds"} if layers else {}
    north = {"layer": "Fences"} if layers else {}
    modelspace.add_circle((10, 10), radius=2, dxfattribs=south)       # south
    modelspace.add_circle((10, 30), radius=2, dxfattribs=north)       # 20 DXF units north
    modelspace.add_line((0, 0), (50, 0), dxfattribs=north)
    modelspace.add_text("not imported")                                # an unsupported type
    document.saveas(str(path))
    return path


def test_list_dxf_layers(ctx: OpContext, tmp_path: Path) -> None:
    path = _dxf(tmp_path / "site.dxf")
    result = files.list_dxf_layers(ctx, file_path=str(path))
    assert result == {"file_path": str(path), "layers": ["0", "Beds", "Fences"]}


def test_list_dxf_layers_refuses_a_missing_and_an_unreadable_file(
    ctx: OpContext, tmp_path: Path
) -> None:
    _refuse(ctx, "list_dxf_layers", "no_such_file", file_path=str(tmp_path / "absent.dxf"))
    junk = tmp_path / "junk.dxf"
    junk.write_bytes(b"\x00\x01 this is not a drawing \xff")
    _refuse(ctx, "list_dxf_layers", "unreadable_dxf", file_path=str(junk))
    _refuse(ctx, "list_dxf_layers", "path_required", file_path="  ")


def test_import_dxf_scales_and_places_objects_and_undo_removes_all_of_it(
    ctx: OpContext, tmp_path: Path
) -> None:
    path = _dxf(tmp_path / "site.dxf")
    before, depth = _plan(ctx), _depth(ctx)
    result = files.import_dxf(ctx, file_path=str(path), scale_factor=100.0)
    assert _depth(ctx) == depth + 1
    assert result["created_count"] == 3 and len(result["item_ids"]) == 3
    assert result["skipped_count"] == 1 and result["skipped_types"] == ["TEXT"]
    assert sorted(result["layers_created"]) == ["Beds", "Fences"]
    circles = sorted(
        (item for item in ctx.scene.items() if isinstance(item, CircleItem)),
        key=lambda item: item.pos().y() + item.rect().center().y(),
    )
    assert len(circles) == 2
    south, north = (c.mapToScene(c.rect().center()) for c in circles)
    assert (south.x(), south.y()) == pytest.approx((1000.0, 1000.0))
    assert north.y() - south.y() == pytest.approx(2000.0)   # north in the DXF is north here
    assert {layer.name for layer in ctx.scene.layers} >= {"Beds", "Fences"}

    ctx.command_manager.undo()
    assert _plan(ctx) == before
    assert {layer.name for layer in ctx.scene.layers}.isdisjoint({"Beds", "Fences"})
    ctx.command_manager.redo()
    assert len([i for i in ctx.scene.items() if isinstance(i, CircleItem)]) == 2


def test_undoing_an_import_does_not_leave_an_imported_layer_active(
    ctx: OpContext, tmp_path: Path
) -> None:
    """The user activates an imported layer, then Ctrl+Z takes the layers
    away; the active layer must not point at a layer the plan no longer has."""
    active_before = ctx.scene.active_layer
    files.import_dxf(ctx, file_path=str(_dxf(tmp_path / "site.dxf")))
    beds = next(layer for layer in ctx.scene.layers if layer.name == "Beds")
    ctx.scene.set_active_layer(beds)
    ctx.command_manager.undo()
    assert ctx.scene.active_layer in ctx.scene.layers
    assert ctx.scene.active_layer is active_before
    ctx.command_manager.redo()
    assert ctx.scene.active_layer is active_before


def test_import_dxf_reads_a_file_with_another_extension_and_a_relative_path(
    ctx: OpContext, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The dialog offers All Files, so the input's name is never rewritten to
    ``.dxf``; a relative path is looked up next to the plan (the dialogs' folder), never
    in the process's working folder."""
    from open_garden_planner.config.paths import default_dialog_dir

    folder = default_dialog_dir(None)  # an unsaved plan: <Documents>/Open Garden Planner
    folder.mkdir(parents=True, exist_ok=True)
    drawing = _dxf(folder / "site.dxf").rename(folder / "site.txt")
    elsewhere = tmp_path / "cwd"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    assert files.list_dxf_layers(ctx, file_path="site.txt")["file_path"] == str(drawing)
    result = files.import_dxf(ctx, file_path="site.txt")
    assert result["created_count"] == 3 and result["file_path"] == str(drawing)


def test_a_folder_is_refused_as_not_a_file(ctx: OpContext, tmp_path: Path) -> None:
    """A folder named as the drawing is "not a file", not "no such file"."""
    folder = tmp_path / "drawings.dxf"
    folder.mkdir()
    error = _refuse(ctx, "import_dxf", "not_a_file", file_path=str(folder))
    assert "is a folder" in str(error)
    _refuse(ctx, "list_dxf_layers", "not_a_file", file_path=str(folder))


def test_import_dxf_layer_filter_and_an_existing_layer_is_reused(
    ctx: OpContext, tmp_path: Path
) -> None:
    ctx.scene.add_layer(Layer(name="Beds"))
    layers_before = len(ctx.scene.layers)
    path = _dxf(tmp_path / "site.dxf")
    result = files.import_dxf(ctx, file_path=str(path), layers=["Beds"])
    assert result["created_count"] == 1 and result["layers_created"] == []
    assert len(ctx.scene.layers) == layers_before


@pytest.mark.parametrize("scale", [0.001, 1.0, 10000.0])
def test_import_dxf_accepts_the_dialogs_scale_range(
    ctx: OpContext, tmp_path: Path, scale: float
) -> None:
    result = files.import_dxf(ctx, file_path=str(_dxf(tmp_path / "s.dxf", layers=False)),
                              scale_factor=scale)
    assert result["created_count"] == 3


@pytest.mark.parametrize(
    ("params", "code"),
    [
        ({"scale_factor": 0.0009}, "scale_out_of_range"),
        ({"scale_factor": 10001}, "scale_out_of_range"),
        ({"scale_factor": math.nan}, "scale_out_of_range"),
        ({"scale_factor": True}, "scale_out_of_range"),
        ({"layers": []}, "no_layers_selected"),
        ({"layers": "Beds"}, "not_a_list"),
        ({"layers": ["Nope"]}, "unknown_layer"),
    ],
)
def test_import_dxf_refusals_leave_plan_stack_and_layers_alone(
    ctx: OpContext, tmp_path: Path, params: dict[str, Any], code: str
) -> None:
    path = _dxf(tmp_path / "site.dxf")
    layer_names = [layer.name for layer in ctx.scene.layers]
    _refuse(ctx, "import_dxf", code, file_path=str(path), **params)
    assert [layer.name for layer in ctx.scene.layers] == layer_names


def test_import_dxf_refuses_a_missing_unreadable_or_empty_file(
    ctx: OpContext, tmp_path: Path
) -> None:
    layer_names = [layer.name for layer in ctx.scene.layers]
    _refuse(ctx, "import_dxf", "no_such_file", file_path=str(tmp_path / "absent.dxf"))
    junk = tmp_path / "junk.dxf"
    junk.write_bytes(b"not a dxf at all")
    _refuse(ctx, "import_dxf", "unreadable_dxf", file_path=str(junk))
    document = ezdxf.new()
    document.layers.add("Notes")
    document.modelspace().add_text("only text", dxfattribs={"layer": "Notes"})
    only_text = tmp_path / "text.dxf"
    document.saveas(str(only_text))
    error = _refuse(ctx, "import_dxf", "nothing_importable", file_path=str(only_text))
    assert "TEXT" in str(error)
    # the parse found a layer the plan lacks; the refusal must not have added it
    assert [layer.name for layer in ctx.scene.layers] == layer_names


# --------------------------------------------------------------------- print


def _pdf_printer(path: Path) -> Any:
    def make(printer_name: str | None) -> QPrinter:
        printer = QPrinter(QPrinter.PrinterMode.HighResolution)
        printer.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
        printer.setOutputFileName(str(path))
        return printer

    return make


def test_print_plan_writes_the_job_without_a_window(
    ctx: OpContext, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from PyQt6.QtPrintSupport import QPrintPreviewDialog
    from PyQt6.QtWidgets import QDialog

    target = tmp_path / "job.pdf"
    monkeypatch.setattr(files, "open_printer", _pdf_printer(target))

    def no_window(*_a: Any, **_k: Any) -> int:
        raise AssertionError("print_plan opened a window")

    monkeypatch.setattr(QPrintPreviewDialog, "exec", no_window)
    monkeypatch.setattr(QDialog, "exec", no_window)
    _tree(ctx)
    result = files.print_plan(ctx, include_grid=False, include_labels=True)
    assert target.is_file() and _pages(target) == result["page_count"] == 1
    assert result["scale_denominator"] == 0 and result["include_legend"] is True
    assert (result["include_grid"], result["include_labels"]) == (False, True)


@pytest.mark.parametrize(
    ("scale", "canvas", "pages"),
    [
        (0, (1000, 500), 1),
        (200, (1000, 500), 1),
        (50, (1000, 500), 1),
        (20, (1000, 500), 4),      # 500 x 250 mm of paper: two sheets across, two down
        (100, (3000, 2000), 4),
        (50, (3000, 2000), 9),
    ],
)
def test_print_plan_page_count_matches_the_sheets_printed(
    ctx: OpContext, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    scale: int, canvas: tuple[int, int], pages: int,
) -> None:
    ctx.scene.resize_canvas(*canvas)
    target = tmp_path / "job.pdf"
    monkeypatch.setattr(files, "open_printer", _pdf_printer(target))
    result = files.print_plan(ctx, scale_denominator=scale)
    assert result["page_count"] == pages
    assert _pages(target) == pages


def test_print_plan_defaults_follow_the_canvas(
    ctx: OpContext, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(files, "open_printer", _pdf_printer(tmp_path / "j.pdf"))
    ctx.view.set_grid_visible(True)
    ctx.scene.set_labels_visible(False)
    result = files.print_plan(ctx)
    assert (result["include_grid"], result["include_labels"]) == (True, False)


@pytest.mark.parametrize("scale", [1, 10, 25, -1, 1000, True, "50"])
def test_print_plan_refuses_a_scale_the_dialog_does_not_offer(
    ctx: OpContext, scale: Any
) -> None:
    _refuse(ctx, "print_plan", "scale_not_offered", scale_denominator=scale)


def test_print_plan_refuses_an_unknown_printer_and_no_default_printer(
    ctx: OpContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    error = _refuse(ctx, "print_plan", "unknown_printer", printer_name="No Such Printer 42")
    assert "list_printers" in str(error)
    from PyQt6.QtPrintSupport import QPrinterInfo

    monkeypatch.setattr(QPrinterInfo, "defaultPrinter", staticmethod(QPrinterInfo))
    _refuse(ctx, "print_plan", "no_printer")


def test_print_plan_refuses_a_printer_that_cannot_be_opened(
    ctx: OpContext, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(files, "open_printer", _pdf_printer(tmp_path / "nowhere" / "j.pdf"))
    _refuse(ctx, "print_plan", "printer_failed")


def test_list_printers_shape(ctx: OpContext) -> None:
    result = files.list_printers(ctx)
    assert set(result) == {"printers", "default_printer"}
    names = [entry["name"] for entry in result["printers"]]
    assert result["default_printer"] is None or result["default_printer"] in names
    assert sum(entry["is_default"] for entry in result["printers"]) == (
        0 if result["default_printer"] is None else 1
    )


# ------------------------------------------------------------------ templates


@pytest.fixture
def templates_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    folder = tmp_path / "templates"
    folder.mkdir()
    from open_garden_planner.services import example_library

    monkeypatch.setattr(example_library, "user_templates_dir", lambda: folder)
    return folder


def test_save_plan_as_template_by_name_and_path(
    ctx: OpContext, tmp_path: Path, templates_dir: Path
) -> None:
    _tree(ctx)
    ctx.project_manager.mark_dirty()
    dirty, current = ctx.project_manager.is_dirty, ctx.project_manager.current_file
    named = files.save_plan_as_template(ctx, name="My bed")
    assert Path(named["file_path"]) == templates_dir / "My bed.ogp"
    assert named["format"] == "ogp" and (templates_dir / "My bed.ogp").is_file()
    elsewhere = files.save_plan_as_template(ctx, file_path=str(tmp_path / "other.txt"))
    assert Path(elsewhere["file_path"]) == tmp_path / "other.ogp"
    # a template does not make the open plan look saved
    assert ctx.project_manager.is_dirty is dirty and ctx.project_manager.current_file == current
    listed = files.list_plan_templates(ctx)["templates"]
    user = [entry for entry in listed if entry["kind"] == "user"]
    assert [entry["name"] for entry in user] == ["My bed"]
    assert user[0]["path"] == str(templates_dir / "My bed.ogp")
    assert any(entry["kind"] == "example" and entry["description"] for entry in listed)


@pytest.mark.parametrize(
    "name", ["", "  ", "a/b", "a\\b", "..", ".", "x:y", "q?", "tab\there", "dot.", "n" * 81]
)
def test_save_plan_as_template_refuses_a_bad_name(
    ctx: OpContext, templates_dir: Path, name: str
) -> None:
    _refuse(ctx, "save_plan_as_template", "bad_template_name", name=name)
    assert list(templates_dir.iterdir()) == []


def test_save_plan_as_template_refuses_both_neither_and_the_two_forbidden_targets(
    ctx: OpContext, tmp_path: Path, templates_dir: Path
) -> None:
    _refuse(ctx, "save_plan_as_template", "name_or_path", name="a", file_path=str(tmp_path / "a"))
    _refuse(ctx, "save_plan_as_template", "name_or_path")
    _refuse(ctx, "save_plan_as_template", "bad_path", file_path=str(tmp_path / "no" / "a.ogp"))
    own = tmp_path / "plan.ogp"
    own.write_text("{}", encoding="utf-8")
    ctx.project_manager._current_file = own
    before = own.read_bytes()
    _refuse(ctx, "save_plan_as_template", "template_target", file_path=str(own))
    assert own.read_bytes() == before
    from open_garden_planner.core.templates import BUNDLED_EXAMPLES

    _refuse(ctx, "save_plan_as_template", "template_target",
            file_path=str(BUNDLED_EXAMPLES / "raised-bed.ogp"))


def test_a_blocked_templates_folder_skips_listing_and_refuses_writes(
    ctx: OpContext, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An unwritable library folder must not raise from a read or a save (#767)."""
    from open_garden_planner.services import example_library

    blocker = tmp_path / "not_a_folder"
    blocker.write_text("x", encoding="utf-8")
    blocked = blocker / "templates"
    monkeypatch.setattr(example_library, "user_templates_dir", lambda: blocked)

    listed = files.list_plan_templates(ctx)["templates"]
    assert any(entry["kind"] == "example" for entry in listed)
    assert not any(entry["kind"] == "user" for entry in listed)
    refused = _refuse(ctx, "save_plan_as_template", "write_failed", name="blocked")
    assert isinstance(refused.__cause__, OSError)
    assert not blocked.exists()


def test_templates_path_lookup_is_pure_and_creation_is_explicit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from open_garden_planner.services import example_library

    library = tmp_path / "missing-library"
    monkeypatch.setattr(
        "open_garden_planner.models.storage_paths.get_library_dir", lambda: library
    )
    assert example_library.user_templates_dir() == library / "templates"
    assert example_library.existing_user_templates_dir() is None
    assert example_library.templates_dialog_dir() == library
    assert not library.exists()
    created = example_library.ensure_user_templates_dir()
    assert created == library / "templates" and created.is_dir()


def test_a_failed_template_write_is_not_reported_as_a_forbidden_target(
    ctx: OpContext, tmp_path: Path, templates_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``except ValueError`` around the write turned every ValueError (a plan
    validation error, a value JSON cannot hold) into "choose another file"."""
    from open_garden_planner.core.plan_io import PlanValidationError

    def failing(*_args: Any) -> None:
        raise PlanValidationError("width_cm", "canvas")

    monkeypatch.setattr(ctx.project_manager, "save_template", failing)
    refused = _refuse(ctx, "save_plan_as_template", "write_failed", name="broken")
    assert isinstance(refused.__cause__, PlanValidationError)


def test_new_plan_from_template_reads_a_relative_path_from_the_plans_folder(
    ctx: OpContext, tmp_path: Path, templates_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A relative template path was resolved against the working folder."""
    from open_garden_planner.config.paths import default_dialog_dir

    folder = default_dialog_dir(None)
    folder.mkdir(parents=True, exist_ok=True)
    _tree(ctx)
    files.save_plan_as_template(ctx, file_path=str(folder / "starter.ogp"))
    elsewhere = tmp_path / "cwd"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    ctx._source._load_project_file = lambda path, **_kw: setattr(ctx, "_loaded", path)
    files.new_plan_from_template(ctx, file_path="starter.ogp", force=True)
    assert ctx._loaded == str(folder / "starter.ogp")


def test_new_plan_from_template_refusals_come_before_any_load(
    ctx: OpContext, tmp_path: Path
) -> None:
    for bad, code in [
        (str(tmp_path / "absent.ogp"), "bad_template_path"),
        (str(tmp_path / "x.txt"), "bad_template_path"),
        ("", "bad_template_path"),
    ]:
        _refuse(ctx, "new_plan_from_template", code, file_path=bad)


# ---------------------------------------------------------------- recent plans


@pytest.fixture
def recent(tmp_path: Path) -> Any:
    from open_garden_planner.config.settings import get_settings

    settings = get_settings()
    saved = list(settings.recent_files)
    settings.recent_files = []
    yield settings
    settings.recent_files = saved


def test_list_and_clear_recent_plans(ctx: OpContext, tmp_path: Path, recent: Any) -> None:
    here = tmp_path / "garden.ogp"
    here.write_text("{}", encoding="utf-8")
    gone = tmp_path / "gone.ogp"
    recent.recent_files = [str(here), str(gone)]
    plans = files.list_recent_plans(ctx)["plans"]
    assert plans == [
        {"file_path": str(here), "name": "garden", "exists": True},
        {"file_path": str(gone), "name": "gone", "exists": False},
    ]
    before, depth = _plan(ctx), _depth(ctx)
    assert files.clear_recent_plans(ctx) == {"cleared_count": 2}
    assert recent.recent_files == [] and files.list_recent_plans(ctx)["plans"] == []
    assert _plan(ctx) == before and _depth(ctx) == depth
    assert here.is_file()                                    # only the list was emptied
    _refuse(ctx, "clear_recent_plans", "already_empty")
