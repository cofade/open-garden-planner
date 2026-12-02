"""Integration tests for US-12.6 — Shopping List.

Covers:
  * Dialog populates with category groups from a synthetic scene.
  * Editing the price cell mutates the item, updates the grand total, and
    persists to ``ProjectManager.shopping_list_prices``.
  * Saving and reloading the project file round-trips entered prices.
  * CSV export round-trips the row count.
  * Amendment Plan dialog's "Add to Shopping List" button calls the
    callback handed to it.
"""
from __future__ import annotations

import csv
import json
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from PyQt6.QtWidgets import QApplication

from open_garden_planner.core import ProjectManager
from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.models.shopping_list import ShoppingListCategory
from open_garden_planner.models.soil_test import SoilTestRecord
from open_garden_planner.services.shopping_list_service import ShoppingListService
from open_garden_planner.services.soil_service import GLOBAL_TARGET_ID, SoilService
from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
from open_garden_planner.ui.canvas.items.circle_item import CircleItem
from open_garden_planner.ui.canvas.items.rectangle_item import RectangleItem
from open_garden_planner.ui.dialogs.amendment_plan_dialog import AmendmentPlanDialog
from open_garden_planner.ui.dialogs.shopping_list_dialog import (
    _COL_HAVE,
    _COL_PRICE,
    ShoppingListDialog,
)
from tests.op_context import standalone_context


def _context(service: ShoppingListService) -> object:
    """The context the app gives the dialog (``operation_context``), over the service's plan."""
    return standalone_context(
        scene=service.scene, project_manager=service.project_manager,
        soil_service=service.soil_service,
    )


def _set_price(service: ShoppingListService, item: object, price: float | None) -> None:
    """Price a row through the operation the dialog and the agent run (one undo step);
    ``ShoppingListService.update_price`` had no production caller and is gone."""
    from open_garden_planner.ui.operations.plan_data import apply_shopping_item

    context = standalone_context(
        scene=service.scene, project_manager=service.project_manager,
        soil_service=service.soil_service,
    )
    if price is None:
        apply_shopping_item(context, item.id, clear_price=True)
    else:
        apply_shopping_item(context, item.id, price=price)


def _add_plant(scene: CanvasScene, common_name: str, source_id: str) -> CircleItem:
    plant = CircleItem(
        center_x=100, center_y=100, radius=20,
        object_type=ObjectType.PERENNIAL,
        name=common_name,
    )
    plant.metadata["plant_species"] = {
        "common_name": common_name,
        "source_id": source_id,
    }
    plant.metadata["plant_instance"] = {"current_spread_cm": 30.0}
    scene.addItem(plant)
    return plant


# ── Dialog population ─────────────────────────────────────────────────────────


class TestDialogPopulation:
    def test_dialog_renders_three_category_groups(self, qtbot) -> None:
        QApplication.instance() or QApplication([])
        scene = CanvasScene(width_cm=5000, height_cm=3000)
        _add_plant(scene, "Tomato", "solanum_lycopersicum")
        # Materials: a deficient bed.
        bed = RectangleItem(0, 0, 200, 100,
                            object_type=ObjectType.GARDEN_BED, name="Bed A")
        scene.addItem(bed)

        pm = ProjectManager()
        soil_service = MagicMock()
        soil_service.get_effective_record.return_value = SoilTestRecord(
            date="2026-04-01", ph=5.8, n_level=3, p_level=3, k_level=3,
        )

        svc = ShoppingListService(scene, soil_service, pm)
        dialog = ShoppingListDialog(service=svc, operation_context=_context(svc))
        qtbot.addWidget(dialog)

        # Three category headers + at least one row each (1 plant, 1 seed gap, 1 material).
        assert dialog._table.rowCount() >= 6
        # Items collected internally span all three categories.
        cats = {i.category for i in dialog._items}
        assert cats == {
            ShoppingListCategory.PLANTS,
            ShoppingListCategory.SEEDS,
            ShoppingListCategory.MATERIALS,
        }

    def test_empty_state_when_nothing_to_buy(self, qtbot) -> None:
        QApplication.instance() or QApplication([])
        scene = CanvasScene(width_cm=5000, height_cm=3000)
        pm = ProjectManager()
        soil_service = MagicMock()
        soil_service.get_effective_record.return_value = None
        svc = ShoppingListService(scene, soil_service, pm)
        dialog = ShoppingListDialog(service=svc, operation_context=_context(svc))
        qtbot.addWidget(dialog)
        # No items collected and the export buttons are disabled.
        assert dialog._items == []
        assert dialog._table.rowCount() == 0
        assert not dialog._csv_button.isEnabled()
        assert not dialog._pdf_button.isEnabled()


# ── Price editing & persistence ───────────────────────────────────────────────


class TestPriceEditing:
    def test_editing_price_cell_persists_to_project_manager(self, qtbot) -> None:
        QApplication.instance() or QApplication([])
        scene = CanvasScene(width_cm=5000, height_cm=3000)
        _add_plant(scene, "Tomato", "solanum_lycopersicum")
        pm = ProjectManager()
        svc = ShoppingListService(scene, MagicMock(), pm)
        dialog = ShoppingListDialog(service=svc, operation_context=_context(svc))
        qtbot.addWidget(dialog)

        # First data row is the plant (header row 0 is the "Plants" group).
        plant_row = 1
        cell = dialog._table.item(plant_row, _COL_PRICE)
        assert cell is not None
        cell.setText("4.00")

        # Service updates item + persists to ProjectManager.
        plant_item = dialog._row_items[plant_row]
        assert plant_item is not None
        assert plant_item.price_each == 4.00
        assert pm.shopping_list_prices.get(plant_item.id) == 4.00
        assert pm.is_dirty
        # Grand-total label populated.
        assert "4.00" in dialog._grand_total_label.text()

    def test_invalid_price_is_ignored_and_resets(self, qtbot) -> None:
        QApplication.instance() or QApplication([])
        scene = CanvasScene(width_cm=5000, height_cm=3000)
        _add_plant(scene, "Tomato", "solanum_lycopersicum")
        pm = ProjectManager()
        svc = ShoppingListService(scene, MagicMock(), pm)
        dialog = ShoppingListDialog(service=svc, operation_context=_context(svc))
        qtbot.addWidget(dialog)

        cell = dialog._table.item(1, _COL_PRICE)
        assert cell is not None
        cell.setText("not-a-number")
        plant_item = dialog._row_items[1]
        assert plant_item is not None
        assert plant_item.price_each is None
        assert pm.shopping_list_prices == {}

    @pytest.mark.parametrize("text", ["nan", "inf", "1e3", "1_000", "1,234.5"])
    def test_a_price_python_alone_would_read_is_ignored(self, qtbot, text) -> None:
        """``float`` reads "nan" (which is not below zero, so the negative-price guard
        let it through and the plan stored NaN), "inf", an exponent and "1_000"; a price
        field reads none of them (#792, review round 1)."""
        QApplication.instance() or QApplication([])
        scene = CanvasScene(width_cm=5000, height_cm=3000)
        _add_plant(scene, "Tomato", "solanum_lycopersicum")
        pm = ProjectManager()
        svc = ShoppingListService(scene, MagicMock(), pm)
        dialog = ShoppingListDialog(service=svc, operation_context=_context(svc))
        qtbot.addWidget(dialog)

        cell = dialog._table.item(1, _COL_PRICE)
        assert cell is not None
        cell.setText(text)
        plant_item = dialog._row_items[1]
        assert plant_item is not None and plant_item.price_each is None
        assert pm.shopping_list_prices == {}
        assert dialog._table.item(1, _COL_PRICE).text() == ""

    def test_negative_price_resets_cell_and_status(self, qtbot) -> None:
        QApplication.instance() or QApplication([])
        scene = CanvasScene(width_cm=5000, height_cm=3000)
        _add_plant(scene, "Tomato", "solanum_lycopersicum")
        pm = ProjectManager()
        svc = ShoppingListService(scene, MagicMock(), pm)
        dialog = ShoppingListDialog(service=svc, operation_context=_context(svc))
        qtbot.addWidget(dialog)

        cell = dialog._table.item(1, _COL_PRICE)
        assert cell is not None
        cell.setText("-5")
        plant_item = dialog._row_items[1]
        assert plant_item is not None
        assert plant_item.price_each is None
        # Cell text is refreshed to empty (not left displaying "-5").
        assert dialog._table.item(1, _COL_PRICE).text() == ""
        assert "Invalid" in dialog._status_label.text()

    def test_comma_decimal_is_accepted(self, qtbot) -> None:
        QApplication.instance() or QApplication([])
        scene = CanvasScene(width_cm=5000, height_cm=3000)
        _add_plant(scene, "Tomato", "solanum_lycopersicum")
        pm = ProjectManager()
        svc = ShoppingListService(scene, MagicMock(), pm)
        dialog = ShoppingListDialog(service=svc, operation_context=_context(svc))
        qtbot.addWidget(dialog)

        cell = dialog._table.item(1, _COL_PRICE)
        assert cell is not None
        cell.setText("2,50")
        plant_item = dialog._row_items[1]
        assert plant_item is not None
        assert plant_item.price_each == 2.50

    def test_zero_price_round_trips_in_dialog(self, qtbot) -> None:
        QApplication.instance() or QApplication([])
        scene = CanvasScene(width_cm=5000, height_cm=3000)
        _add_plant(scene, "Tomato", "solanum_lycopersicum")
        pm = ProjectManager()
        svc = ShoppingListService(scene, MagicMock(), pm)
        dialog = ShoppingListDialog(service=svc, operation_context=_context(svc))
        qtbot.addWidget(dialog)

        cell = dialog._table.item(1, _COL_PRICE)
        assert cell is not None
        cell.setText("0")
        plant_item = dialog._row_items[1]
        assert plant_item is not None
        assert plant_item.price_each == 0.0
        assert pm.shopping_list_prices.get(plant_item.id) == 0.0


# ── PDF pagination ────────────────────────────────────────────────────────────


class TestPdfPagination:
    def test_grand_total_only_on_final_page(self, tmp_path: Path) -> None:
        from PyQt6.QtCore import QRectF

        from open_garden_planner.models.shopping_list import (
            ShoppingListCategory as Cat,
        )
        from open_garden_planner.models.shopping_list import (
            ShoppingListItem,
        )
        from open_garden_planner.services.pdf_report_service import (
            _section_pages,
            _shopping_list_rows,
            _table_rows_per_page,
        )

        # 200 priced items — guaranteed to overflow A4 portrait.
        items = [
            ShoppingListItem(
                id=f"x:{i}", category=Cat.PLANTS, name=f"Plant {i}",
                quantity=1.0, unit="x", price_each=1.0,
            )
            for i in range(200)
        ]
        # The ONE paginator of the report (#870): a small page rect cuts 200
        # rows into several pages, and one row stays on one page.
        small_rect = QRectF(0, 0, 595, 842)  # A4 portrait points
        rows = _shopping_list_rows(items)
        per_page = _table_rows_per_page(small_rect)
        assert len(_section_pages(rows, per_page)) > 1
        assert len(_section_pages(rows[:1], per_page)) == 1

        # End-to-end PDF render runs to completion without infinite loop.
        out = tmp_path / "shopping_paginated.pdf"
        from open_garden_planner.services.pdf_report_service import PdfReportService
        PdfReportService.export_shopping_list_to_pdf(items, out)
        assert out.exists() and out.stat().st_size > 0

    def test_the_grand_total_is_the_footer_of_the_last_page_only(
        self, tmp_path: Path, monkeypatch
    ) -> None:
        from open_garden_planner.models.shopping_list import (
            ShoppingListCategory as Cat,
        )
        from open_garden_planner.models.shopping_list import ShoppingListItem
        from open_garden_planner.services import pdf_report_service as svc

        items = [
            ShoppingListItem(
                id=f"x:{i}", category=Cat.PLANTS, name=f"Plant {i}",
                quantity=1.0, unit="x", price_each=1.25,
            )
            for i in range(200)
        ]
        seen: list[str | None] = []
        real = svc._render_table_page

        def spy(painter, page_rect, title, columns, rows, first_index=0,
                empty_text="", footer=None):
            seen.append(footer)
            real(painter, page_rect, title, columns, rows, first_index,
                 empty_text, footer)

        monkeypatch.setattr(svc, "_render_table_page", spy)
        svc.PdfReportService.export_shopping_list_to_pdf(
            items, tmp_path / "shopping_footer.pdf"
        )
        assert len(seen) > 1
        assert all(footer is None for footer in seen[:-1])
        assert seen[-1] is not None and "Grand total" in seen[-1]



# ── Project save/load round-trip ──────────────────────────────────────────────


class TestProjectRoundTrip:
    def test_prices_round_trip_through_save_load(self, tmp_path: Path) -> None:
        QApplication.instance() or QApplication([])
        scene = CanvasScene(width_cm=5000, height_cm=3000)
        _add_plant(scene, "Tomato", "solanum_lycopersicum")
        pm = ProjectManager()
        svc = ShoppingListService(scene, MagicMock(), pm)

        items = svc.build()
        plant = next(i for i in items if i.category is ShoppingListCategory.PLANTS)
        _set_price(svc, plant, 3.25)

        save_path = tmp_path / "garden.ogp"
        pm.save(scene, save_path)

        # Verify the on-disk JSON includes prices.
        on_disk = json.loads(save_path.read_text(encoding="utf-8"))
        assert on_disk["shopping_list_prices"][plant.id] == 3.25

        # Fresh manager + fresh scene — prices come back.
        pm2 = ProjectManager()
        scene2 = CanvasScene(width_cm=5000, height_cm=3000)
        pm2.load(scene2, save_path)
        assert pm2.shopping_list_prices.get(plant.id) == 3.25


# ── CSV export ────────────────────────────────────────────────────────────────


class TestCsvExport:
    def test_export_round_trips_rows(self, tmp_path: Path, qtbot) -> None:
        QApplication.instance() or QApplication([])
        scene = CanvasScene(width_cm=5000, height_cm=3000)
        _add_plant(scene, "Tomato", "solanum_lycopersicum")
        _add_plant(scene, "Basil", "ocimum_basilicum")
        pm = ProjectManager()
        svc = ShoppingListService(scene, MagicMock(), pm)
        items = svc.build()

        from open_garden_planner.services.export_service import ExportService
        out = tmp_path / "shopping.csv"
        n = ExportService.export_shopping_list_to_csv(items, out)
        assert n == len(items)

        with open(out, encoding="utf-8") as f:
            reader = csv.DictReader(f)
            rows = list(reader)
        assert len(rows) == len(items)
        names = {r["name"] for r in rows}
        assert "Tomato" in names
        assert "Basil" in names

    def test_csv_export_uses_utf8_bom(self, tmp_path: Path, qtbot) -> None:
        """Excel on Windows reads UTF-8 as Latin-1 unless a BOM is present."""
        QApplication.instance() or QApplication([])
        scene = CanvasScene(width_cm=5000, height_cm=3000)
        _add_plant(scene, "Tomato", "solanum_lycopersicum")
        pm = ProjectManager()
        svc = ShoppingListService(scene, MagicMock(), pm)
        items = svc.build()

        from open_garden_planner.services.export_service import ExportService
        out = tmp_path / "shopping.csv"
        ExportService.export_shopping_list_to_csv(items, out)

        raw = out.read_bytes()
        assert raw.startswith(b"\xef\xbb\xbf"), "CSV should start with UTF-8 BOM"


# ── Owned-item exclusion (Have toggle) ────────────────────────────────────────


class TestExcludedItems:
    """The Have checkbox dims rows + excludes them from totals and exports."""

    def test_csv_export_skips_excluded_items(self, tmp_path: Path, qtbot) -> None:
        from PyQt6.QtCore import Qt as _Qt
        QApplication.instance() or QApplication([])
        scene = CanvasScene(width_cm=5000, height_cm=3000)
        _add_plant(scene, "Tomato", "solanum_lycopersicum")
        _add_plant(scene, "Basil", "ocimum_basilicum")
        pm = ProjectManager()
        svc = ShoppingListService(scene, MagicMock(), pm)
        dialog = ShoppingListDialog(service=svc, operation_context=_context(svc))
        qtbot.addWidget(dialog)

        # Tick "Have" on the first plant data row → exclusion persists to pm.
        plant_row = 1
        excluded_item = dialog._row_items[plant_row]
        assert excluded_item is not None
        have_cell = dialog._table.item(plant_row, _COL_HAVE)
        assert have_cell is not None
        have_cell.setCheckState(_Qt.CheckState.Checked)
        assert pm.is_shopping_item_excluded(excluded_item.id)

        # CSV writes only the non-excluded rows. Each species also appears as
        # a seed-gap row, so assert by (category, name) to disambiguate from
        # the seed entry that legitimately stays.
        from open_garden_planner.services.export_service import ExportService
        out = tmp_path / "shopping.csv"
        n = ExportService.export_shopping_list_to_csv(dialog._exportable_items(), out)
        with open(out, encoding="utf-8-sig") as f:
            rows = list(csv.DictReader(f))
        assert n == len(rows)
        plant_rows = {(r["category"], r["name"]) for r in rows
                      if r["category"] == ShoppingListCategory.PLANTS.value}
        assert (ShoppingListCategory.PLANTS.value, excluded_item.name) not in plant_rows
        # The other plant must still be present.
        kept = next(i for i in dialog._items
                    if i.category is ShoppingListCategory.PLANTS and i.id != excluded_item.id)
        assert (ShoppingListCategory.PLANTS.value, kept.name) in plant_rows

    def test_the_export_button_runs_export_csv_and_leaves_owned_rows_out(
        self, tmp_path: Path, qtbot, monkeypatch
    ) -> None:
        """#826 group B: Export CSV runs the agent's ``export_csv``; the button's file and
        the tool's file are the same, and neither holds a row ticked "Have" (before, the
        tool wrote the owned rows too, against ``set_shopping_item``'s own description)."""
        from PyQt6.QtCore import Qt as _Qt
        from PyQt6.QtWidgets import QFileDialog

        from open_garden_planner.ui.operations.files import export_csv

        scene = CanvasScene(width_cm=5000, height_cm=3000)
        _add_plant(scene, "Tomato", "solanum_lycopersicum")
        _add_plant(scene, "Basil", "ocimum_basilicum")
        pm = ProjectManager()
        svc = ShoppingListService(scene, MagicMock(), pm)
        context = _context(svc)
        dialog = ShoppingListDialog(service=svc, operation_context=context)
        qtbot.addWidget(dialog)
        excluded_item = dialog._row_items[1]
        assert excluded_item is not None
        have_cell = dialog._table.item(1, _COL_HAVE)
        assert have_cell is not None
        have_cell.setCheckState(_Qt.CheckState.Checked)

        by_button = tmp_path / "button.csv"
        monkeypatch.setattr(
            QFileDialog, "getSaveFileName", lambda *_a, **_k: (str(by_button), "")
        )
        dialog._csv_button.click()
        by_tool = tmp_path / "tool.csv"
        written = export_csv(context, kind="shopping_list", file_path=str(by_tool))

        button_rows = by_button.read_text(encoding="utf-8-sig")
        assert button_rows == by_tool.read_text(encoding="utf-8-sig")
        rows = list(csv.DictReader(button_rows.splitlines()))
        assert written["row_count"] == len(rows) == len(dialog._exportable_items())
        assert excluded_item.id not in {i.id for i in dialog._exportable_items()}
        assert (ShoppingListCategory.PLANTS.value, excluded_item.name) not in {
            (r["category"], r["name"]) for r in rows
        }
        assert dialog._status_label.text().endswith("button.csv")

    def test_grand_total_excludes_owned_items(self, qtbot) -> None:
        from PyQt6.QtCore import Qt as _Qt
        QApplication.instance() or QApplication([])
        scene = CanvasScene(width_cm=5000, height_cm=3000)
        _add_plant(scene, "Tomato", "solanum_lycopersicum")
        _add_plant(scene, "Basil", "ocimum_basilicum")
        pm = ProjectManager()
        svc = ShoppingListService(scene, MagicMock(), pm)
        dialog = ShoppingListDialog(service=svc, operation_context=_context(svc))
        qtbot.addWidget(dialog)

        # Two priced rows: 4.00 and 7.00 → grand total = 11.00.
        for row, price in ((1, "4.00"), (2, "7.00")):
            cell = dialog._table.item(row, _COL_PRICE)
            assert cell is not None
            cell.setText(price)
        assert "11.00" in dialog._grand_total_label.text()

        # Tick Have on row 1 → grand total drops by that row's total (4.00 → 7.00 left).
        excluded_item = dialog._row_items[1]
        assert excluded_item is not None
        have_cell = dialog._table.item(1, _COL_HAVE)
        assert have_cell is not None
        have_cell.setCheckState(_Qt.CheckState.Checked)
        assert "7.00" in dialog._grand_total_label.text()
        assert "11.00" not in dialog._grand_total_label.text()

    def test_have_checkbox_persists_through_round_trip(self, tmp_path: Path, qtbot) -> None:
        from PyQt6.QtCore import Qt as _Qt
        QApplication.instance() or QApplication([])
        scene = CanvasScene(width_cm=5000, height_cm=3000)
        _add_plant(scene, "Tomato", "solanum_lycopersicum")
        pm = ProjectManager()
        svc = ShoppingListService(scene, MagicMock(), pm)
        dialog = ShoppingListDialog(service=svc, operation_context=_context(svc))
        qtbot.addWidget(dialog)

        plant_row = 1
        excluded_item = dialog._row_items[plant_row]
        assert excluded_item is not None
        have_cell = dialog._table.item(plant_row, _COL_HAVE)
        assert have_cell is not None
        have_cell.setCheckState(_Qt.CheckState.Checked)

        save_path = tmp_path / "garden.ogp"
        pm.save(scene, save_path)

        # Reopen with a fresh manager + scene → exclusion restored.
        pm2 = ProjectManager()
        scene2 = CanvasScene(width_cm=5000, height_cm=3000)
        pm2.load(scene2, save_path)
        assert pm2.is_shopping_item_excluded(excluded_item.id)

        # And the dialog rebuilt against the loaded project pre-ticks the box.
        # Rebuild plant since load wipes scene; add the same plant ID.
        _add_plant(scene2, "Tomato", "solanum_lycopersicum")
        svc2 = ShoppingListService(scene2, MagicMock(), pm2)
        dialog2 = ShoppingListDialog(service=svc2)
        qtbot.addWidget(dialog2)
        cell2 = dialog2._table.item(plant_row, _COL_HAVE)
        assert cell2 is not None
        assert cell2.checkState() == _Qt.CheckState.Checked


# ── Amendment Plan handoff ────────────────────────────────────────────────────


class TestAmendmentPlanHandoff:
    def test_add_to_shopping_list_triggers_callback(self, qtbot) -> None:
        QApplication.instance() or QApplication([])
        scene = CanvasScene(width_cm=5000, height_cm=3000)
        bed = RectangleItem(0, 0, 200, 100,
                            object_type=ObjectType.GARDEN_BED, name="Bed A")
        scene.addItem(bed)

        pm = ProjectManager()
        # Use real SoilService backed by ProjectManager so global record is found.
        pm.set_soil_test_history(GLOBAL_TARGET_ID,
                                 _make_global_history())
        soil_service = SoilService(pm)

        called = []
        dialog = AmendmentPlanDialog(
            canvas_scene=scene,
            soil_service=soil_service,
            on_add_to_shopping_list=lambda: called.append(True),
        )
        qtbot.addWidget(dialog)
        assert dialog._aggregated  # has at least one substance
        dialog._on_add_to_shopping_list_clicked()
        assert called == [True]


# ── Helpers ───────────────────────────────────────────────────────────────────


def _make_global_history():  # type: ignore[no-untyped-def]
    from open_garden_planner.models.soil_test import SoilTestHistory
    history = SoilTestHistory(target_id=GLOBAL_TARGET_ID)
    history.records.append(
        SoilTestRecord(date="2026-04-01", ph=5.8, n_level=3, p_level=3, k_level=3)
    )
    return history


# ── Orphan price pruning (issue #178) ─────────────────────────────────────────


class TestPricePrune:
    def test_prune_removes_orphan_entry_on_save_reload(self, qtbot, tmp_path) -> None:
        """Prices for removed plants must not survive a save/reload cycle."""
        QApplication.instance() or QApplication([])
        scene = CanvasScene(width_cm=5000, height_cm=3000)
        plant = _add_plant(scene, "Tomato", "tomato-1")

        pm = ProjectManager()
        svc = ShoppingListService(scene, MagicMock(), pm)

        # Record a price for the plant.
        items = svc.build()
        plant_item = next(i for i in items if i.category is ShoppingListCategory.PLANTS)
        _set_price(svc, plant_item, 2.50)
        assert pm.shopping_list_prices

        # Remove the plant, then simulate what save() does: prune + save.
        scene.removeItem(plant)
        svc.prune_stale_prices()

        project_path = tmp_path / "prune_test.ogp"
        pm.save(scene, project_path)

        # Reload and verify no orphan price.
        pm2 = ProjectManager()
        pm2.load(CanvasScene(width_cm=5000, height_cm=3000), project_path)
        assert pm2.shopping_list_prices == {}

    def test_prune_preserves_price_for_surviving_item(self, qtbot, tmp_path) -> None:
        """Prices for plants still on the canvas survive a prune."""
        QApplication.instance() or QApplication([])
        scene = CanvasScene(width_cm=5000, height_cm=3000)
        _add_plant(scene, "Basil", "basil-1")

        pm = ProjectManager()
        svc = ShoppingListService(scene, MagicMock(), pm)

        items = svc.build()
        plant_item = next(i for i in items if i.category is ShoppingListCategory.PLANTS)
        _set_price(svc, plant_item, 1.50)
        svc.prune_stale_prices()  # nothing stale

        assert pm.shopping_list_prices == {plant_item.id: 1.50}


# ── Soil fill + mulch in dialog (issue #177) ──────────────────────────────────


def _no_amendments_soil_service() -> MagicMock:
    """Return a mock SoilService that skips amendment calculation (record=None)."""
    svc = MagicMock()
    svc.get_effective_record.return_value = None
    return svc


class TestSoilMulchMaterials:
    def test_soil_and_mulch_rows_appear_in_dialog(self, qtbot) -> None:
        """Materials section must include Soil fill (m³) and Mulch (m²) when beds exist."""
        QApplication.instance() or QApplication([])
        scene = CanvasScene(width_cm=5000, height_cm=3000)
        bed = RectangleItem(0, 0, 100, 100, object_type=ObjectType.GARDEN_BED, name="Bed A")
        scene.addItem(bed)

        pm = ProjectManager()
        svc = ShoppingListService(scene, _no_amendments_soil_service(), pm)
        items = svc.build()

        material_ids = {i.id for i in items if i.category.name == "MATERIALS"}
        assert "soil_fill:m3" in material_ids
        assert "mulch:m2" in material_ids

    def test_soil_fill_price_persists_through_dialog(self, qtbot) -> None:
        """A price entered for the Soil fill row must round-trip through build()."""
        QApplication.instance() or QApplication([])
        scene = CanvasScene(width_cm=5000, height_cm=3000)
        bed = RectangleItem(0, 0, 100, 100, object_type=ObjectType.GARDEN_BED, name="Bed A")
        scene.addItem(bed)

        pm = ProjectManager()
        svc = ShoppingListService(scene, _no_amendments_soil_service(), pm)
        dialog = ShoppingListDialog(service=svc, parent=None, operation_context=_context(svc))
        qtbot.addWidget(dialog)

        soil_item = next(i for i in svc.build() if i.id == "soil_fill:m3")
        _set_price(svc, soil_item, 15.00)

        rebuilt = next(i for i in svc.build() if i.id == "soil_fill:m3")
        assert rebuilt.price_each == pytest.approx(15.00)
