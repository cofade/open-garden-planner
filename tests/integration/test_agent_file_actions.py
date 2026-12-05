"""The File menu through a real MCP client and through the GUI handlers (#823).

Each tool is called over a real MCP connection with the write token, on the app's own
provider graph; each GUI handler is driven with its dialogs answered, and both routes
run the SAME operation, which the byte-identical files, the one undo step and the
unchanged "changed" flag prove.
"""

from __future__ import annotations

import csv
import xml.etree.ElementTree as ET
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import ezdxf
import pytest
from PyQt6.QtGui import QImage
from PyQt6.QtPdf import QPdfDocument
from PyQt6.QtPrintSupport import QPrinter
from PyQt6.QtWidgets import QDialog, QFileDialog, QMessageBox

from open_garden_planner.config.settings import get_settings
from open_garden_planner.core.templates import BUNDLED_EXAMPLES
from open_garden_planner.services.export_service import ExportService
from open_garden_planner.ui.operations import files as file_operations
from tests.parity.harness import Harness, harness
from tests.parity.scenarios._common import plant, rectangle


@pytest.fixture
def h(qtbot: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[Harness]:
    with harness(qtbot, monkeypatch, tmp_path) as built:
        built.reset()
        yield built


def _pages(path: Path) -> int:
    document = QPdfDocument(None)
    document.load(str(path))
    count = document.pageCount()
    document.close()
    return count


def _answer_save_dialog(monkeypatch: pytest.MonkeyPatch, path: Path) -> None:
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_a, **_k: (str(path), ""))


def _answer_open_dialog(monkeypatch: pytest.MonkeyPatch, path: Path) -> None:
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *_a, **_k: (str(path), ""))


def _accept(monkeypatch: pytest.MonkeyPatch, dialog: type[QDialog]) -> None:
    monkeypatch.setattr(dialog, "exec", lambda _self: QDialog.DialogCode.Accepted)


def _site_dxf(path: Path) -> Path:
    document = ezdxf.new()
    document.layers.add("Fences")
    msp = document.modelspace()
    msp.add_circle((10, 10), radius=2, dxfattribs={"layer": "Fences"})
    msp.add_circle((10, 30), radius=2, dxfattribs={"layer": "Fences"})
    msp.add_line((0, 0), (50, 0), dxfattribs={"layer": "Fences"})
    msp.add_text("unsupported")
    document.saveas(str(path))
    return path


#: A plan on another computer, as the owner may have opened it before asking an agent.
REMOTE_PLAN = Path(r"\\10.0.0.1\share\garden.ogp")


def _local_unc(path: Path) -> str:
    """The same path as a UNC path to this computer (``//localhost/<drive>$/...``)."""
    drive = path.drive.rstrip(":")
    rest = str(path)[len(path.drive) + 1:].replace("\\", "/")
    return f"//localhost/{drive}$/{rest}"


# ------------------------------------------------------------- PNG and SVG


def test_export_png_over_mcp_is_the_calculated_size_and_the_gui_writes_the_same_bytes(
    h: Harness, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rectangle(h, {})
    plant(h, {})
    tool_file = tmp_path / "by-tool.png"
    result = h.call("export_png", {"file_path": str(tool_file), "dpi": 150, "output_width_cm": 29.7})
    assert not result.is_error, result.text
    expected = ExportService.calculate_image_size(
        h.scene.width_cm, h.scene.height_cm, 29.7, 150
    )
    image = QImage(str(tool_file))
    assert (image.width(), image.height()) == expected
    value = result.value()
    assert (value["width_px"], value["height_px"], value["format"]) == (*expected, "png")
    assert result.pushes == 0 and result.operations == ["export_png"]

    from open_garden_planner.ui.dialogs.export_dialog import ExportPngDialog

    gui_file = tmp_path / "by-menu.png"
    _accept(monkeypatch, ExportPngDialog)
    _answer_save_dialog(monkeypatch, gui_file)
    h.app._on_export_png()
    assert gui_file.read_bytes() == tool_file.read_bytes()


def test_export_png_over_mcp_refuses_out_of_range_and_writes_nothing(
    h: Harness, tmp_path: Path
) -> None:
    for arguments, phrase in [
        ({"dpi": 601, "output_width_cm": 29.7}, "dpi must be a whole number between 72 and 600"),
        ({"dpi": 150, "output_width_cm": 501.0}, "output_width_cm must lie between 1 and 500"),
    ]:
        refused = h.call("export_png", {"file_path": str(tmp_path / "x.png"), **arguments})
        assert refused.is_error and phrase in refused.text
    gone = h.call("export_png", {"file_path": str(tmp_path / "nowhere" / "x.png")})
    assert gone.is_error and "Parent directory does not exist" in gone.text
    assert not list(tmp_path.glob("**/x.png"))


def test_export_svg_over_mcp_is_xml_with_the_title_and_the_gui_writes_the_same_file(
    h: Harness, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rectangle(h, {})
    tool_file = tmp_path / "by-tool.svg"
    result = h.call("export_svg", {"file_path": str(tool_file)})
    assert not result.is_error, result.text
    root = ET.parse(tool_file).getroot()
    ns = {"svg": "http://www.w3.org/2000/svg"}
    assert root.findtext("svg:title", namespaces=ns) == h.project.display_name
    assert root.findtext("svg:desc", namespaces=ns) == "Created with Open Garden Planner"

    gui_file = tmp_path / "by-menu.svg"
    _answer_save_dialog(monkeypatch, gui_file)
    h.app._on_export_svg()
    assert gui_file.read_bytes() == tool_file.read_bytes()


# ------------------------------------------------------------- CSV and PDF


def test_export_csv_plant_list_over_mcp_and_the_gui_write_the_same_rows(
    h: Harness, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bag: dict[str, Any] = {}
    plant(h, bag, "a", species="Tomato", x=300.0, y=300.0)
    plant(h, bag, "b", species="Basil", x=600.0, y=300.0)
    rectangle(h, bag)
    tool_file = tmp_path / "by-tool.csv"
    result = h.call("export_csv", {"kind": "plant_list", "file_path": str(tool_file)})
    assert not result.is_error, result.text
    with open(tool_file, encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    assert result.value()["row_count"] == len(rows) == 2

    gui_file = tmp_path / "by-menu.csv"
    _answer_save_dialog(monkeypatch, gui_file)
    h.app._on_export_plant_csv()
    assert gui_file.read_bytes() == tool_file.read_bytes()


def test_export_csv_over_mcp_replaces_an_existing_file(h: Harness, tmp_path: Path) -> None:
    target = tmp_path / "keep.csv"
    target.write_text("old", encoding="utf-8")
    result = h.call("export_csv", {"kind": "shopping_list", "file_path": str(target)})
    assert not result.is_error, result.text
    assert result.value()["file_path"] == str(target)
    assert "category" in target.read_text(encoding="utf-8-sig")
    assert "old" not in target.read_text(encoding="utf-8-sig")
    # a second call replaces it again, as the description says
    assert not h.call(
        "export_csv", {"kind": "shopping_list", "file_path": str(target)}
    ).is_error


def test_export_csv_over_mcp_writes_a_local_unc_or_reaches_the_writer(
    h: Harness, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The local host is accepted: a real write when the share is writable, else the writer.

    On this Windows machine ``//localhost/<drive>$/...`` (the admin share) is writable,
    so the real CSV writer writes the file. On a runner without that share (or on
    POSIX) the filesystem is mocked for the local-host acceptance only and the writer
    is stubbed; the policy and the operation are real either way. No skip.
    """
    real_target: Path | None = None
    if tmp_path.drive:
        candidate = Path(_local_unc(tmp_path / "unc.csv"))
        try:
            candidate.parent.mkdir(parents=True, exist_ok=True)
            candidate.write_text("probe", encoding="utf-8")
            candidate.unlink()
        except OSError:
            real_target = None
        else:
            real_target = candidate
    if real_target is not None:
        result = h.call(
            "export_csv", {"kind": "shopping_list", "file_path": str(real_target)}
        )
        assert not result.is_error, result.text
        assert result.value()["file_path"] == str(real_target)
        assert "category" in real_target.read_text(encoding="utf-8-sig")
        return

    target = Path("//localhost/C$/ogp-test/unc.csv")
    written: list[Path] = []

    def fake_export(_items: Any, path: Path) -> int:
        written.append(Path(path))
        return 0

    with monkeypatch.context() as patch:
        patch.setattr(Path, "is_dir", lambda _self: True)
        patch.setattr(ExportService, "export_shopping_list_to_csv", fake_export)
        result = h.call("export_csv", {"kind": "shopping_list", "file_path": str(target)})
    assert not result.is_error, result.text
    assert result.value()["file_path"] == str(target)
    assert written == [target]


@pytest.mark.parametrize(
    "refused", ["//10.0.0.1/s/x.csv", "//10.0.0.1\\s\\x.csv", "\\\\?\\C:\\x.csv"]
)
def test_export_csv_over_mcp_refuses_other_computers_paths(
    h: Harness, refused: str
) -> None:
    before = h.plan()
    result = h.call("export_csv", {"kind": "shopping_list", "file_path": refused})
    assert result.is_error and "Network paths to other computers" in result.text
    assert result.pushes == 0 and h.plan() == before


def test_export_csv_over_mcp_refuses_a_drive_relative_path(h: Harness) -> None:
    result = h.call("export_csv", {"kind": "shopping_list", "file_path": "C:foo.csv"})
    assert result.is_error and "drive-relative" in result.text


def test_open_plan_over_mcp_reads_a_relative_path_from_the_plan_folder(
    h: Harness, tmp_path: Path
) -> None:
    plans = tmp_path / "plans"
    plans.mkdir()
    plan = plans / "garden.ogp"
    h.project.save(h.scene, plan)
    h.project._current_file = plan
    result = h.call("open_plan", {"file_path": "garden.ogp", "force": True})
    assert not result.is_error, result.text
    assert result.value()["file_path"] == str(plan)
    assert h.project.current_file == plan


def test_export_csv_over_mcp_uses_a_relative_path_from_the_plan_folder(
    h: Harness, tmp_path: Path
) -> None:
    original = h.project.current_file
    plans = tmp_path / "plans"
    plans.mkdir()
    h.project._current_file = plans / "garden.ogp"
    try:
        result = h.call(
            "export_csv", {"kind": "shopping_list", "file_path": "../relative.csv"}
        )
    finally:
        h.project._current_file = original
    target = tmp_path / "relative.csv"
    assert not result.is_error, result.text
    assert Path(result.value()["file_path"]).resolve() == target.resolve()
    assert "category" in target.read_text(encoding="utf-8-sig")


def test_export_csv_over_mcp_strips_trailing_dots_before_its_suffix(
    h: Harness, tmp_path: Path
) -> None:
    result = h.call(
        "export_csv",
        {"kind": "shopping_list", "file_path": str(tmp_path / "dots.csv...")},
    )
    assert not result.is_error, result.text
    assert (tmp_path / "dots.csv").exists()
    assert not (tmp_path / "dots.csv....csv").exists()
    assert result.value()["file_path"] == str(tmp_path / "dots.csv")


def test_an_agents_relative_export_from_a_remote_plan_refuses_before_probing_it(
    h: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The guard sees the EFFECTIVE path: the remote plan's folder is never probed."""
    original = h.project.current_file
    h.project._current_file = REMOTE_PLAN

    def fail(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("the remote plan folder was probed")

    try:
        with monkeypatch.context() as patch:
            patch.setattr(Path, "is_dir", fail)
            result = h.call(
                "export_csv", {"kind": "shopping_list", "file_path": "out.csv"}
            )
    finally:
        h.project._current_file = original
    assert result.is_error and "Network paths to other computers" in result.text


def test_an_agents_default_export_from_a_remote_plan_refuses(h: Harness) -> None:
    original = h.project.current_file
    h.project._current_file = REMOTE_PLAN
    try:
        result = h.call("export_csv", {"kind": "shopping_list"})
    finally:
        h.project._current_file = original
    assert result.is_error and "Network paths to other computers" in result.text


def test_an_agents_save_without_a_path_refuses_a_remote_plan(
    h: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    original = h.project.current_file
    h.project._current_file = REMOTE_PLAN

    def fail(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("the remote plan file was probed")

    try:
        with monkeypatch.context() as patch:
            patch.setattr(Path, "exists", fail)
            result = h.call("save_plan", {})
    finally:
        h.project._current_file = original
    assert result.is_error and "Network paths to other computers" in result.text


def test_an_agents_photo_with_a_remote_plan_refuses_before_resolving_it(
    h: Harness, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    original = h.project.current_file
    h.project._current_file = REMOTE_PLAN

    def fail(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("the remote plan path was resolved")

    try:
        with monkeypatch.context() as patch:
            patch.setattr(Path, "resolve", fail)
            result = h.call(
                "add_journal_note",
                {
                    "x": 10.0,
                    "y": 10.0,
                    "text": "leaf",
                    "photo_file": str(tmp_path / "leaf.png"),
                },
            )
    finally:
        h.project._current_file = original
    assert result.is_error and "Network paths to other computers" in result.text


def test_create_season_over_mcp_refuses_a_remote_source_for_an_agent(
    h: Harness, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    original = h.project.current_file
    h.project._current_file = REMOTE_PLAN

    def fail(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("the remote source plan was probed")

    try:
        with monkeypatch.context() as patch:
            patch.setattr(Path, "exists", fail)
            result = h.call(
                "create_season",
                {"year": 2026, "file_path": str(tmp_path / "next.ogp")},
            )
    finally:
        h.project._current_file = original
    assert result.is_error and "Network paths to other computers" in result.text


def test_the_gui_relative_export_from_a_remote_plan_still_reaches_the_writer(
    h: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The owner picked the share: the GUI path is not refused by the agent policy."""
    original = h.project.current_file
    h.project._current_file = REMOTE_PLAN
    written: list[Path] = []

    def fake_export(_items: Any, path: Path) -> int:
        written.append(Path(path))
        return 0

    try:
        with monkeypatch.context() as patch:
            patch.setattr(Path, "is_dir", lambda _self: True)
            patch.setattr(ExportService, "export_shopping_list_to_csv", fake_export)
            file_operations.export_csv(
                h.app._agent_host.op_context, kind="shopping_list", file_path="out.csv"
            )
    finally:
        h.project._current_file = original
    assert written == [REMOTE_PLAN.parent / "out.csv"]


def test_the_real_file_tools_write_and_replace_files_under_home(
    h: Harness, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The named writers, through the real tool handlers, with ``~`` and overwrite."""
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    targets = {
        "export_csv": tmp_path / "out.csv",
        "export_png": tmp_path / "out.png",
        "export_svg": tmp_path / "out.svg",
        "export_dxf": tmp_path / "out.dxf",
        "export_pdf": tmp_path / "out.pdf",
        "save_plan": tmp_path / "out.ogp",
        "save_plan_as_template": tmp_path / "template.ogp",
    }
    for target in targets.values():
        target.write_text("old", encoding="utf-8")

    calls = [
        ("export_csv", {"kind": "shopping_list", "file_path": "~/out.csv"}),
        ("export_png", {"file_path": "~/out.png"}),
        ("export_svg", {"file_path": "~/out.svg"}),
        ("export_dxf", {"file_path": "~/out.dxf"}),
        ("export_pdf", {"file_path": "~/out.pdf"}),
        ("save_plan", {"file_path": "~/out.ogp"}),
        ("save_plan_as_template", {"file_path": "~/template.ogp"}),
    ]
    for tool, arguments in calls:
        result = h.call(tool, arguments)
        assert not result.is_error, f"{tool}: {result.text}"
        assert result.value()["file_path"] == str(targets[tool]), tool

    assert "category" in targets["export_csv"].read_text(encoding="utf-8-sig")
    assert QImage(str(targets["export_png"])).width() > 0
    assert ET.parse(targets["export_svg"]).getroot().tag.endswith("svg")
    assert targets["export_dxf"].stat().st_size > 0
    assert targets["export_dxf"].read_text(encoding="utf-8") != "old"
    assert _pages(targets["export_pdf"]) > 0
    for name in ("save_plan", "save_plan_as_template"):
        text = targets[name].read_text(encoding="utf-8")
        assert text.lstrip().startswith("{") and text != "old", name

    # The same tools through a RELATIVE path whose name ends in dots: the plan's
    # folder is the base and the suffix is forced after the dots are stripped.
    plans = tmp_path / "plans"
    plans.mkdir()
    relative_targets = {
        "export_csv": tmp_path / "rel.csv",
        "export_png": tmp_path / "rel.png",
        "export_svg": tmp_path / "rel.svg",
        "export_dxf": tmp_path / "rel.dxf",
        "export_pdf": tmp_path / "rel.pdf",
        "save_plan": tmp_path / "rel.ogp",
        "save_plan_as_template": tmp_path / "rel-template.ogp",
    }
    for target in relative_targets.values():
        target.write_text("old", encoding="utf-8")
    relative_calls = [
        ("export_csv", "../rel.csv..."),
        ("export_png", "../rel.png..."),
        ("export_svg", "../rel.svg..."),
        ("export_dxf", "../rel.dxf..."),
        ("export_pdf", "../rel.pdf..."),
        ("save_plan", "../rel.ogp..."),
        ("save_plan_as_template", "../rel-template.ogp..."),
    ]
    original = h.project.current_file
    try:
        for tool, relative in relative_calls:
            h.project._current_file = plans / "garden.ogp"
            arguments = {"file_path": relative}
            if tool == "export_csv":
                arguments["kind"] = "shopping_list"
            result = h.call(tool, arguments)
            assert not result.is_error, f"{tool}: {result.text}"
            assert (
                Path(result.value()["file_path"]).resolve()
                == relative_targets[tool].resolve()
            ), tool
    finally:
        h.project._current_file = original
    assert "category" in relative_targets["export_csv"].read_text(encoding="utf-8-sig")
    assert QImage(str(relative_targets["export_png"])).width() > 0
    assert ET.parse(relative_targets["export_svg"]).getroot().tag.endswith("svg")
    assert relative_targets["export_dxf"].stat().st_size > 0
    assert relative_targets["export_dxf"].read_text(encoding="utf-8") != "old"
    assert _pages(relative_targets["export_pdf"]) > 0
    for name in ("save_plan", "save_plan_as_template"):
        text = relative_targets[name].read_text(encoding="utf-8")
        assert text.lstrip().startswith("{") and text != "old", name


def test_export_pdf_over_mcp_page_count_follows_the_options(h: Harness, tmp_path: Path) -> None:
    plant(h, {})
    default = tmp_path / "default.pdf"
    assert not h.call("export_pdf", {"file_path": str(default)}).is_error
    lean = tmp_path / "lean.pdf"
    assert not h.call(
        "export_pdf",
        {"file_path": str(lean), "include_cover": False, "include_plant_list": False,
         "author": "A. Gardener"},
    ).is_error
    assert _pages(lean) == _pages(default) - 2
    # include_bed_details only adds pages for beds; garden notes / harvest add their pages
    fuller = tmp_path / "fuller.pdf"
    assert not h.call(
        "export_pdf",
        {"file_path": str(fuller), "include_garden_notes": True, "include_harvest_summary": True},
    ).is_error
    assert _pages(fuller) > _pages(default)


def test_the_pdf_menu_entry_runs_the_operation_with_the_dialogs_answers(
    h: Harness, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from open_garden_planner.ui.dialogs.pdf_report_dialog import PdfReportDialog

    plant(h, {})
    by_tool = tmp_path / "tool.pdf"
    assert not h.call("export_pdf", {"file_path": str(by_tool)}).is_error
    by_menu = tmp_path / "menu.pdf"
    _accept(monkeypatch, PdfReportDialog)
    _answer_save_dialog(monkeypatch, by_menu)
    h.app._on_export_pdf_report()
    assert _pages(by_menu) == _pages(by_tool)


# --------------------------------------------------------------------- DXF


def test_import_dxf_over_mcp_is_one_undo_step_that_removes_objects_and_layers(
    h: Harness, tmp_path: Path
) -> None:
    path = _site_dxf(tmp_path / "site.dxf")
    listed = h.call("list_dxf_layers", {"file_path": str(path)})
    assert not listed.is_error and listed.value()["layers"] == ["0", "Fences"]
    before, depth = h.plan(), h.depth()
    result = h.call("import_dxf", {"file_path": str(path), "scale_factor": 100.0,
                                   "layers": ["Fences"]})
    assert not result.is_error, result.text
    summary = result.value()
    assert summary["created_count"] == 3 and summary["layers_created"] == ["Fences"]
    assert h.depth() == depth + 1 and result.pushes == 1
    names = {obj["item_id"]: obj for obj in h.plan()["objects"]}
    assert set(summary["item_ids"]) <= set(names)

    undone = h.call("undo")
    assert not undone.is_error
    assert h.plan() == before and h.depth() == depth
    assert "Fences" not in [layer.name for layer in h.scene.layers]


def test_the_dxf_menu_entry_is_one_undo_step_too(
    h: Harness, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from open_garden_planner.ui.dialogs.dxf_import_dialog import DxfImportDialog

    path = _site_dxf(tmp_path / "site.dxf")
    _answer_open_dialog(monkeypatch, path)
    _accept(monkeypatch, DxfImportDialog)
    before, depth = h.plan(), h.depth()
    h.app._on_import_dxf()
    assert h.depth() == depth + 1
    assert "Fences" in [layer.name for layer in h.scene.layers]
    h.commands.undo()
    assert h.plan() == before


def test_the_dxf_menu_entry_says_so_when_nothing_is_importable(
    h: Harness, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from open_garden_planner.ui.dialogs.dxf_import_dialog import DxfImportDialog

    document = ezdxf.new()
    document.modelspace().add_text("only text")
    path = tmp_path / "text.dxf"
    document.saveas(str(path))
    shown: list[str] = []
    monkeypatch.setattr(QMessageBox, "information",
                        lambda _parent, title, *_a: shown.append(title))
    _answer_open_dialog(monkeypatch, path)
    _accept(monkeypatch, DxfImportDialog)
    before, depth = h.plan(), h.depth()
    h.app._on_import_dxf()
    assert shown == ["Nothing Imported"]
    assert h.plan() == before and h.depth() == depth


# ------------------------------------------------------------------- print


def _pdf_printer(path: Path) -> Any:
    def make(printer_name: str | None) -> QPrinter:
        printer = QPrinter(QPrinter.PrinterMode.HighResolution)
        printer.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
        printer.setOutputFileName(str(path))
        return printer

    return make


def test_print_plan_over_mcp_prints_to_a_pdf_printer_and_opens_no_window(
    h: Harness, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from PyQt6.QtPrintSupport import QPrintPreviewDialog

    job = tmp_path / "job.pdf"
    monkeypatch.setattr(file_operations, "open_printer", _pdf_printer(job))

    def no_window(*_a: Any, **_k: Any) -> int:
        raise AssertionError("print_plan opened a window")

    monkeypatch.setattr(QPrintPreviewDialog, "exec", no_window)
    monkeypatch.setattr(QDialog, "exec", no_window)
    plant(h, {})
    result = h.call("print_plan", {"scale_denominator": 0, "include_grid": False})
    assert not result.is_error, result.text
    assert result.value()["page_count"] == 1 == _pages(job)
    assert result.pushes == 0


def test_list_printers_and_an_unknown_printer(h: Harness) -> None:
    listed = h.call("list_printers")
    assert not listed.is_error
    assert set(listed.value()) == {"printers", "default_printer"}
    refused = h.call("print_plan", {"printer_name": "No Such Printer 42"})
    assert refused.is_error and "No printer named 'No Such Printer 42'" in refused.text


# --------------------------------------------------------------- templates


def test_templates_list_save_and_start_a_new_plan_from_one(
    h: Harness, tmp_path: Path
) -> None:
    listed = h.call("list_plan_templates")
    assert not listed.is_error
    templates = listed.value()["templates"]
    examples = [entry for entry in templates if entry["kind"] == "example"]
    assert examples and all(entry["description"] for entry in examples)
    raised = next(entry for entry in examples if Path(entry["path"]).name == "raised-bed.ogp")
    assert Path(raised["path"]).parent.parent in {BUNDLED_EXAMPLES, BUNDLED_EXAMPLES.parent} or \
        BUNDLED_EXAMPLES in Path(raised["path"]).parents

    rectangle(h, {})
    assert h.project.is_dirty
    recent_before = list(get_settings().recent_files)
    # unsaved changes: refused until force; the plan stays as it is
    before = h.plan()
    refused = h.call("new_plan_from_template", {"file_path": raised["path"]})
    assert refused.is_error and "unsaved changes" in refused.text and h.plan() == before

    result = h.call("new_plan_from_template", {"file_path": raised["path"], "force": True})
    assert not result.is_error, result.text
    value = result.value()
    assert value["file_path"] is None and value["opened_as_copy"] is True
    assert value["was_dirty"] is True
    assert h.project.current_file is None and h.project.is_dirty
    assert list(get_settings().recent_files) == recent_before
    # the new plan has no file name, so save_plan without a path refuses
    nameless = h.call("save_plan", {})
    assert nameless.is_error and "pass file_path" in nameless.text

    # the template file itself was not written
    untouched = Path(raised["path"])
    assert untouched.is_file()
    again = h.call("new_plan_from_template", {"file_path": str(tmp_path / "not-a-plan.ogp"),
                                              "force": True})
    assert again.is_error and "No such plan file" in again.text


def test_new_plan_from_template_refuses_a_file_that_is_not_a_plan(
    h: Harness, tmp_path: Path
) -> None:
    junk = tmp_path / "junk.ogp"
    junk.write_text("this is not json", encoding="utf-8")
    rectangle(h, {})
    before = h.plan()
    refused = h.call("new_plan_from_template", {"file_path": str(junk), "force": True})
    assert refused.is_error and "could not be opened as a plan" in refused.text
    assert h.plan() == before


def test_save_plan_as_template_leaves_the_open_plan_exactly_as_it_was(
    h: Harness, tmp_path: Path
) -> None:
    rectangle(h, {})
    assert h.project.is_dirty
    current = h.project.current_file
    result = h.call("save_plan_as_template", {"file_path": str(tmp_path / "mine.ogp")})
    assert not result.is_error, result.text
    assert (tmp_path / "mine.ogp").is_file()
    assert h.project.is_dirty and h.project.current_file == current
    assert result.pushes == 0
    onto_bundled = h.call("save_plan_as_template",
                          {"file_path": str(BUNDLED_EXAMPLES / "mine.ogp")})
    assert onto_bundled.is_error and "outside the open plan's own file" in onto_bundled.text
    assert not (BUNDLED_EXAMPLES / "mine.ogp").exists()
    assert h.call("save_plan_as_template", {"name": "a/b"}).is_error


def test_save_plan_as_template_with_a_remote_current_plan_refuses_before_resolving_it(
    h: Harness, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """is_forbidden_template_target resolves the current plan; an agent must not touch it."""
    original = h.project.current_file
    h.project._current_file = REMOTE_PLAN

    def fail(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("the remote current plan was resolved or probed")

    target = tmp_path / "template.ogp"
    try:
        with monkeypatch.context() as patch:
            patch.setattr(Path, "resolve", fail)
            patch.setattr(Path, "exists", fail)
            result = h.call("save_plan_as_template", {"file_path": str(target)})
    finally:
        h.project._current_file = original
    assert result.is_error and "Network paths to other computers" in result.text
    assert not target.exists()


def test_the_template_menu_entries_run_the_same_operations(
    h: Harness, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rectangle(h, {})
    target = tmp_path / "menu-template.ogp"
    monkeypatch.setattr(QMessageBox, "question",
                        lambda *_a, **_k: QMessageBox.StandardButton.Save)
    _answer_save_dialog(monkeypatch, target)
    h.app._on_save_template()
    assert target.is_file() and h.project.is_dirty

    monkeypatch.setattr(QMessageBox, "question",
                        lambda *_a, **_k: QMessageBox.StandardButton.Discard)
    _answer_open_dialog(monkeypatch, target)
    h.app._on_new_from_template()
    assert h.project.current_file is None and h.project.is_dirty
    assert h.plan()["objects"], "the template's rectangle is in the new plan"


# --------------------------------------------------------- recent and new plan


def test_recent_plans_list_and_clear_over_mcp_and_from_the_menu(
    h: Harness, tmp_path: Path
) -> None:
    settings = get_settings()
    saved = list(settings.recent_files)
    here = tmp_path / "garden.ogp"
    here.write_text("{}", encoding="utf-8")
    try:
        settings.recent_files = [str(here), str(tmp_path / "gone.ogp")]
        listed = h.call("list_recent_plans")
        assert [(p["name"], p["exists"]) for p in listed.value()["plans"]] == [
            ("garden", True), ("gone", False)
        ]
        h.app._populate_recent_menu()
        operations = {a.property("ogp_operation") for a in h.app._recent_menu.actions()}
        assert {"open_plan", "clear_recent_plans"} <= operations
        cleared = h.call("clear_recent_plans")
        assert cleared.value() == {"cleared_count": 2} and settings.recent_files == []
        again = h.call("clear_recent_plans")
        assert again.is_error and "already empty" in again.text
        settings.recent_files = [str(here)]
        h.app._on_clear_recent_files()
        assert settings.recent_files == []
    finally:
        settings.recent_files = saved


@pytest.mark.parametrize("year", [2000, 2026, 2100])
def test_new_plan_with_a_garden_year_sets_the_season(h: Harness, year: int) -> None:
    result = h.call("new_plan", {"force": True, "garden_year": year})
    assert not result.is_error, result.text
    assert h.project.season_year == year


@pytest.mark.parametrize("year", [1999, 2101, True])
def test_new_plan_refuses_a_year_outside_the_dialogs_range(h: Harness, year: Any) -> None:
    rectangle(h, {})
    before = h.plan()
    refused = h.call("new_plan", {"force": True, "garden_year": year})
    assert refused.is_error and h.plan() == before


def test_new_plan_without_a_year_is_as_before(h: Harness) -> None:
    assert not h.call("new_plan", {"force": True}).is_error
    assert h.project.season_year is None and not h.project.is_dirty


def test_the_new_project_menu_entry_runs_the_operation_with_the_dialogs_year(
    h: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    from open_garden_planner.ui.dialogs import NewProjectDialog

    _accept(monkeypatch, NewProjectDialog)
    h.app._on_new_project()
    assert h.project.season_year is None


def test_the_dxf_export_menu_entry_writes_a_drawing_the_tool_can_read_back(
    h: Harness, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rectangle(h, {})
    target = tmp_path / "menu.dxf"
    _answer_save_dialog(monkeypatch, target)
    h.app._on_export_dxf()
    assert ezdxf.readfile(str(target)).modelspace().query("LWPOLYLINE")
    read_back = h.call("list_dxf_layers", {"file_path": str(target)})
    assert not read_back.is_error and read_back.value()["layers"]
