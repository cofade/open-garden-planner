"""Parity scenarios: files and the document (``agent_api/tools/files.py``).

#823 adds the File menu's tools. ``print_plan`` prints to the SYSTEM's default printer; a
test never does that, so its set-up replaces ``open_printer``'s default printer with a
PDF-writing one (through the harness's ``monkeypatch``, undone with the test). A NAMED
printer still goes to the real lookup, which is what the refusal exercises.

Every path is inside the test's own ``tmp_path`` (``bag["files"]``). ``new_plan`` and
``open_plan`` replace the document and reset the undo stack; the four file writers
write a file and push nothing. All six are declared ``not_undoable``, which the
harness asserts (no command pushed); the checks prove the effect.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

import ezdxf
from PyQt6.QtGui import QImage
from PyQt6.QtPdf import QPdfDocument
from PyQt6.QtPrintSupport import QPrinter

from open_garden_planner.config.settings import get_settings
from open_garden_planner.core.templates import BUNDLED_EXAMPLES
from open_garden_planner.services.export_service import ExportService
from open_garden_planner.ui.operations import files as file_operations
from tests.parity.harness import Harness, Result
from tests.parity.scenario import Bag, Refusal, Scenario, Variant
from tests.parity.scenarios._common import plant, rectangle


def _dirty(h: Harness, bag: Bag) -> None:
    rectangle(h, bag)


def _garden(h: Harness, bag: Bag) -> None:
    rectangle(h, bag)
    plant(h, bag, x=900.0, y=900.0)


def _saved_then_dirty(h: Harness, bag: Bag) -> None:
    path = Path(bag["files"]) / "saved.ogp"
    rectangle(h, bag)
    h.setup("save_plan", {"file_path": str(path)})
    bag["saved"] = str(path)
    h.setup("new_plan", {"force": True})
    rectangle(h, bag, "other", x=1200.0, y=1200.0)


def _path(name: str) -> object:
    return lambda bag: {"file_path": str(Path(bag["files"]) / name)}


def _written(name: str) -> object:
    def check(h: Harness, bag: Bag, result: Result) -> None:
        path = Path(bag["files"]) / name
        assert path.is_file() and path.stat().st_size > 0, path

    return check


def _check_new(h: Harness, bag: Bag, result: Result) -> None:
    assert h.depth() == 0 and h.plan()["objects"] == []
    assert result.value()["was_dirty"] is True


def _check_open(h: Harness, bag: Bag, result: Result) -> None:
    ids = {obj["item_id"] for obj in h.plan()["objects"]}
    assert bag["rect"] in ids and bag["other"] not in ids
    assert h.depth() == 0


# -- #823: pictures, DXF, printing, templates, the recent list ------------------------


def _plant_rows(result: Result) -> None:
    assert result.value()["row_count"] == 1, "the one perennial of the garden plan"


def _check_png(h: Harness, bag: Bag, result: Result) -> None:
    expected = ExportService.calculate_image_size(
        h.scene.width_cm, h.scene.height_cm, 20.0, 72
    )
    image = QImage(str(Path(bag["files"]) / "plan.png"))
    assert (image.width(), image.height()) == expected
    assert (result.value()["width_px"], result.value()["height_px"]) == expected


def _check_svg(h: Harness, bag: Bag, result: Result) -> None:
    root = ET.parse(Path(bag["files"]) / "plan.svg").getroot()
    ns = {"svg": "http://www.w3.org/2000/svg"}
    assert root.findtext("svg:title", namespaces=ns) == h.project.display_name


def _dxf_site(h: Harness, bag: Bag) -> None:
    """A garden plan and a DXF with two circles (the second 20 units north) and a line."""
    _garden(h, bag)
    document = ezdxf.new()
    document.layers.add("Fences")
    msp = document.modelspace()
    msp.add_circle((10, 10), radius=2, dxfattribs={"layer": "Fences"})
    msp.add_circle((10, 30), radius=2, dxfattribs={"layer": "Fences"})
    msp.add_line((0, 0), (50, 0), dxfattribs={"layer": "Fences"})
    msp.add_text("unsupported")
    path = Path(bag["files"]) / "site.dxf"
    document.saveas(str(path))
    bag["dxf"] = str(path)


def _dxf_only_text(h: Harness, bag: Bag) -> None:
    _garden(h, bag)
    document = ezdxf.new()
    document.modelspace().add_text("only text")
    path = Path(bag["files"]) / "text.dxf"
    document.saveas(str(path))
    bag["dxf"] = str(path)


def _dxf_junk(h: Harness, bag: Bag) -> None:
    _garden(h, bag)
    path = Path(bag["files"]) / "junk.dxf"
    path.write_bytes(b"not a drawing")
    bag["dxf"] = str(path)


def _check_layers(h: Harness, bag: Bag, result: Result) -> None:
    assert result.value()["layers"] == ["0", "Fences"]


def _check_import(h: Harness, bag: Bag, result: Result) -> None:
    summary = result.value()
    assert summary["created_count"] == 3 and summary["layers_created"] == ["Fences"]
    assert summary["skipped_types"] == ["TEXT"]
    ids = {obj["item_id"] for obj in h.plan()["objects"]}
    assert set(summary["item_ids"]) <= ids and len(summary["item_ids"]) == 3


_REAL_OPEN_PRINTER = file_operations.open_printer


def _printing(h: Harness, bag: Bag) -> None:
    """A garden plan, and the default printer replaced by one that writes ``job.pdf``."""
    _garden(h, bag)
    job = Path(bag["files"]) / "job.pdf"
    bag["job"] = str(job)

    def open_printer(printer_name: str | None) -> QPrinter:
        if printer_name is not None:
            return _REAL_OPEN_PRINTER(printer_name)
        printer = QPrinter(QPrinter.PrinterMode.HighResolution)
        printer.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
        printer.setOutputFileName(str(job))
        return printer

    h.monkeypatch.setattr(file_operations, "open_printer", open_printer)


def _check_printed(h: Harness, bag: Bag, result: Result) -> None:
    document = QPdfDocument(None)
    document.load(bag["job"])
    pages = document.pageCount()
    document.close()
    assert pages == result.value()["page_count"] == 1


def _check_printers(h: Harness, bag: Bag, result: Result) -> None:
    assert set(result.value()) == {"printers", "default_printer"}


def _dirty_plan(h: Harness, bag: Bag) -> None:
    rectangle(h, bag)


def _check_templates(h: Harness, bag: Bag, result: Result) -> None:
    kinds = {entry["kind"] for entry in result.value()["templates"]}
    assert "example" in kinds


def _check_template_saved(h: Harness, bag: Bag, result: Result) -> None:
    assert (Path(bag["files"]) / "mine.ogp").is_file()
    assert h.project.is_dirty, "a template does not make the open plan look saved"


def _check_from_template(h: Harness, bag: Bag, result: Result) -> None:
    value = result.value()
    assert value["file_path"] is None and value["opened_as_copy"] is True
    assert value["was_dirty"] is True
    assert h.project.current_file is None and h.project.is_dirty
    assert bag["rect"] not in {obj["item_id"] for obj in h.plan()["objects"]}


def _recents(h: Harness, bag: Bag) -> None:
    _garden(h, bag)
    get_settings().recent_files = [str(Path(bag["files"]) / "a.ogp")]


def _no_recents(h: Harness, bag: Bag) -> None:
    _garden(h, bag)
    get_settings().recent_files = []


def _check_recent_list(h: Harness, bag: Bag, result: Result) -> None:
    assert [plan["exists"] for plan in result.value()["plans"]] == [False]


def _check_cleared(h: Harness, bag: Bag, result: Result) -> None:
    assert result.value() == {"cleared_count": 1} and get_settings().recent_files == []


#: A file in a directory that does not exist: every file writer refuses it, and
#: creates nothing (no directory, no file).
NO_DIR = "no-such-directory/plan"
NO_PARENT = "Parent directory does not exist: "

SCENARIOS: dict[str, Scenario] = {
    "save_plan": Scenario(
        setup=_garden,
        call=_path("plan.ogp"),
        check=_written("plan.ogp"),
        refusals=(
            Refusal({}, "No file is currently open — pass file_path", setup=_dirty,
                    redo=True),
        ),
    ),
    "export_pdf": Scenario(
        setup=_garden,
        call=lambda bag: {"file_path": str(Path(bag["files"]) / "plan.pdf"), "paper_size": "A4"},
        check=_written("plan.pdf"),
        refusals=(Refusal(_path(f"{NO_DIR}.pdf"), NO_PARENT, setup=_garden),),
        variants=(
            # #823: the options of File > Export PDF Report
            Variant(
                lambda bag: {
                    "file_path": str(Path(bag["files"]) / "lean.pdf"), "orientation": "portrait",
                    "include_cover": False, "include_garden_notes": True,
                    "include_harvest_summary": True, "author": "A. Gardener",
                },
                setup=_garden,
                check=_written("lean.pdf"),
            ),
        ),
    ),
    "export_dxf": Scenario(
        setup=_garden,
        call=_path("plan.dxf"),
        check=_written("plan.dxf"),
        refusals=(Refusal(_path(f"{NO_DIR}.dxf"), NO_PARENT, setup=_garden),),
    ),
    "export_csv": Scenario(
        setup=_garden,
        call=lambda bag: {
            "kind": "shopping_list", "file_path": str(Path(bag["files"]) / "list.csv")
        },
        check=_written("list.csv"),
        refusals=(
            Refusal(
                lambda bag: {
                    "kind": "shopping_list", "file_path": str(Path(bag["files"]) / f"{NO_DIR}.csv")
                },
                NO_PARENT,
                setup=_garden,
            ),
        ),
        variants=(
            # #823: the plant list (trees, shrubs and perennials, no sun-map wait)
            Variant(
                lambda bag: {
                    "kind": "plant_list", "file_path": str(Path(bag["files"]) / "plants.csv")
                },
                setup=_garden,
                check=lambda h, bag, result: (
                    _written("plants.csv")(h, bag, result),
                    _plant_rows(result),
                )[0],
            ),
        ),
    ),
    "export_png": Scenario(
        setup=_garden,
        call=lambda bag: {
            "file_path": str(Path(bag["files"]) / "plan.png"), "dpi": 72, "output_width_cm": 20.0
        },
        check=_check_png,
        refusals=(
            Refusal(
                lambda bag: {"file_path": str(Path(bag["files"]) / "x.png"), "dpi": 601,
                             "output_width_cm": 20.0},
                "dpi must be a whole number between 72 and 600", setup=_garden,
            ),
            Refusal(
                lambda bag: {"file_path": str(Path(bag["files"]) / "x.png"), "dpi": 72,
                             "output_width_cm": 0.5},
                "output_width_cm must lie between 1 and 500", setup=_garden,
            ),
            Refusal(
                lambda bag: {"file_path": str(Path(bag["files"]) / f"{NO_DIR}.png"), "dpi": 72,
                             "output_width_cm": 20.0},
                NO_PARENT, setup=_garden,
            ),
        ),
    ),
    "export_svg": Scenario(
        setup=_garden,
        call=lambda bag: {
            "file_path": str(Path(bag["files"]) / "plan.svg"), "output_width_cm": 20.0
        },
        check=_check_svg,
        refusals=(
            Refusal(
                lambda bag: {"file_path": str(Path(bag["files"]) / "x.svg"),
                             "output_width_cm": 600.0},
                "output_width_cm must lie between 1 and 500", setup=_garden,
            ),
            Refusal(_path(f"{NO_DIR}.svg"), NO_PARENT, setup=_garden),
        ),
    ),
    "list_dxf_layers": Scenario(
        setup=_dxf_site,
        call=lambda bag: {"file_path": bag["dxf"]},
        check=_check_layers,
        refusals=(
            Refusal(_path("absent.dxf"), "No such DXF file: ", setup=_garden),
            Refusal(lambda bag: {"file_path": bag["dxf"]}, "could not be read as a DXF file",
                    setup=_dxf_junk),
        ),
    ),
    "import_dxf": Scenario(
        setup=_dxf_site,
        call=lambda bag: {"file_path": bag["dxf"], "scale_factor": 100.0},
        check=_check_import,
        refusals=(
            Refusal(lambda bag: {"file_path": bag["dxf"], "scale_factor": 0.0},
                    "scale_factor must lie between 0.001 and 10000", setup=_dxf_site, redo=True),
            Refusal(lambda bag: {"file_path": bag["dxf"], "layers": ["Nope"]},
                    "The DXF file has no layer 'Nope'", setup=_dxf_site),
            Refusal(lambda bag: {"file_path": bag["dxf"]}, "No supported entities found",
                    setup=_dxf_only_text),
            Refusal(lambda bag: {"file_path": bag["dxf"]}, "could not be imported",
                    setup=_dxf_junk),
            Refusal(_path("absent.dxf"), "No such DXF file: ", setup=_garden),
        ),
        variants=(
            Variant(lambda bag: {"file_path": bag["dxf"], "layers": ["Fences"]},
                    setup=_dxf_site),
        ),
    ),
    "list_printers": Scenario(call={}, check=_check_printers),
    "print_plan": Scenario(
        setup=_printing,
        call={"scale_denominator": 0, "include_grid": False, "include_labels": True},
        check=_check_printed,
        refusals=(
            Refusal({"printer_name": "No Such Printer 42"},
                    "No printer named 'No Such Printer 42'", setup=_garden),
            Refusal({"scale_denominator": 25}, "scale_denominator must be 0", setup=_printing),
        ),
    ),
    "list_plan_templates": Scenario(call={}, check=_check_templates),
    "save_plan_as_template": Scenario(
        setup=_dirty_plan,
        call=lambda bag: {"file_path": str(Path(bag["files"]) / "mine.ogp")},
        check=_check_template_saved,
        refusals=(
            Refusal({}, "Pass exactly one of name", setup=_dirty_plan),
            Refusal({"name": "a/b"}, "A template name is 1 to 80 characters", setup=_dirty_plan),
            Refusal(
                {"file_path": str(BUNDLED_EXAMPLES / "mine.ogp")},
                "outside the open plan's own file and outside the bundled examples",
                setup=_dirty_plan,
            ),
            Refusal(_path(f"{NO_DIR}.ogp"), NO_PARENT, setup=_dirty_plan),
        ),
    ),
    "new_plan_from_template": Scenario(
        setup=_dirty_plan,
        call={"file_path": str(BUNDLED_EXAMPLES / "raised-bed.ogp"), "force": True},
        check=_check_from_template,
        refusals=(
            Refusal({"file_path": str(BUNDLED_EXAMPLES / "raised-bed.ogp")},
                    "The open plan has unsaved changes. Re-run with force=true",
                    setup=_dirty_plan),
            Refusal(lambda bag: {"file_path": str(Path(bag["files"]) / "absent.ogp"),
                                 "force": True},
                    "No such plan file: ", setup=_dirty_plan),
        ),
    ),
    "list_recent_plans": Scenario(setup=_recents, call={}, check=_check_recent_list),
    "clear_recent_plans": Scenario(
        setup=_recents,
        call={},
        check=_check_cleared,
        refusals=(Refusal({}, "The recent list is already empty", setup=_no_recents),),
    ),
    "new_plan": Scenario(
        setup=_dirty,
        call={"force": True},
        check=_check_new,
        refusals=(
            Refusal({}, "The open plan has unsaved changes. Re-run with force=true", setup=_dirty),
            Refusal({"force": True, "width_cm": 10.0}, "Invalid plan value (canvas): width_cm"),
            Refusal({"force": True, "garden_year": 1999},
                    "garden_year must be a whole year between 2000 and 2100"),
        ),
    ),
    "open_plan": Scenario(
        setup=_saved_then_dirty,
        call=lambda bag: {"file_path": bag["saved"], "force": True},
        check=_check_open,
        refusals=(
            Refusal(lambda bag: {"file_path": bag["saved"]}, "The open plan has unsaved changes. Re-run with force=true"),
            Refusal(
                lambda bag: {"file_path": str(Path(bag["files"]) / "absent.ogp"), "force": True},
                "No such plan file: ",
            ),
        ),
    ),
    "export_shopping_list_pdf": Scenario(
        setup=_garden,
        call=lambda bag: {"file_path": str(Path(bag["files"]) / "shopping_list.pdf")},
        check=lambda _h, bag, result: _check_shopping_pdf(bag, result),
        refusals=(
            Refusal(
                lambda bag: {"file_path": str(Path(bag["files"]) / "no_such_dir" / "list.pdf")},
                "does not exist",
            ),
        ),
    ),
}


def _check_shopping_pdf(bag: Bag, result: Result) -> None:
    value = result.value()
    out = Path(value["file_path"])
    assert out.exists() and out.stat().st_size > 0
    assert value["format"] == "pdf"
