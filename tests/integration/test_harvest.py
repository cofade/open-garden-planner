"""Integration tests for US-C1 — harvest tracking / yield log (#188).

Covers:
  * HarvestRecord / HarvestHistory serialisation round-trip
  * Add / Edit / Delete commands undo/redo
  * The journal link: Add creates a pin-less ``harvest``-tagged note; undo removes it
  * .ogp save/load round-trip + backwards-compat (missing ``harvest_logs``)
  * Season carryover keeps year-stamped harvest history
  * Garden-wide aggregation + CSV export
  * HarvestView dashboard renders rows and emits navigation
  * HarvestLogDialog round-trips entered values
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from open_garden_planner.core import (
    AddHarvestRecordCommand,
    DeleteHarvestRecordCommand,
    EditHarvestRecordCommand,
    ProjectManager,
)
from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.models.harvest_log import HarvestHistory, HarvestRecord
from open_garden_planner.services.export_service import ExportService
from open_garden_planner.services.harvest_aggregation import aggregate_by_species_year
from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
from open_garden_planner.ui.canvas.items.rectangle_item import RectangleItem
from open_garden_planner.ui.views.harvest_view import HarvestView


@pytest.fixture()
def project_manager(qtbot: object) -> ProjectManager:
    return ProjectManager()


@pytest.fixture()
def scene(qtbot: object) -> CanvasScene:
    return CanvasScene(width_cm=1000, height_cm=800)


# ---------------------------------------------------------------------------
# Data model
# ---------------------------------------------------------------------------

class TestHarvestRecord:
    def test_round_trip_all_fields(self) -> None:
        rec = HarvestRecord(
            date="2026-06-24",
            quantity=2.5,
            unit="kg",
            quality="excellent",
            notes="first picking",
            photo_path="harvest_photos/abc.jpg",
            journal_note_id="note-1",
        )
        rt = HarvestRecord.from_dict(rec.to_dict())
        assert rt.date == "2026-06-24"
        assert rt.quantity == 2.5
        assert rt.unit == "kg"
        assert rt.quality == "excellent"
        assert rt.notes == "first picking"
        assert rt.photo_path == "harvest_photos/abc.jpg"
        assert rt.journal_note_id == "note-1"

    def test_history_round_trip_caches_species(self) -> None:
        hist = HarvestHistory(
            target_id="p1",
            species_key="tomato",
            species_name="Tomato",
            records=[HarvestRecord(date="2026-06-24", quantity=1.0, unit="kg")],
        )
        rt = HarvestHistory.from_dict(hist.to_dict())
        assert rt.species_key == "tomato"
        assert rt.species_name == "Tomato"
        assert len(rt.records) == 1


# ---------------------------------------------------------------------------
# Commands + journal link
# ---------------------------------------------------------------------------

class TestHarvestCommands:
    def test_add_creates_history_and_journal_note(
        self, project_manager: ProjectManager
    ) -> None:
        rec = HarvestRecord(date="2026-06-24", quantity=2.5, unit="kg")
        cmd = AddHarvestRecordCommand(
            project_manager, "p1", rec, species_key="tomato", species_name="Tomato"
        )
        cmd.execute()
        history = project_manager.get_harvest_history("p1")
        assert len(history.records) == 1
        assert history.species_key == "tomato"
        # A pin-less, harvest-tagged journal note was created.
        notes = project_manager.garden_journal_notes
        assert len(notes) == 1
        note = next(iter(notes.values()))
        assert note["tags"] == ["harvest"]
        assert "Tomato" in note["text"]
        # The record links back to it.
        assert history.records[0].journal_note_id == note["id"]

    def test_undo_removes_record_and_note(
        self, project_manager: ProjectManager
    ) -> None:
        rec = HarvestRecord(date="2026-06-24", quantity=2.5, unit="kg")
        cmd = AddHarvestRecordCommand(
            project_manager, "p1", rec, species_key="tomato", species_name="Tomato"
        )
        cmd.execute()
        cmd.undo()
        assert "p1" not in project_manager.harvest_logs
        assert project_manager.garden_journal_notes == {}

    def test_edit_updates_record_and_note(
        self, project_manager: ProjectManager
    ) -> None:
        rec = HarvestRecord(date="2026-06-24", quantity=2.5, unit="kg")
        AddHarvestRecordCommand(
            project_manager, "p1", rec, species_key="tomato", species_name="Tomato"
        ).execute()
        note_id = project_manager.get_harvest_history("p1").records[0].journal_note_id

        edited = HarvestRecord(
            id=rec.id,
            date="2026-06-25",
            quantity=4.0,
            unit="kg",
            journal_note_id=note_id,
        )
        EditHarvestRecordCommand(project_manager, "p1", edited).execute()
        history = project_manager.get_harvest_history("p1")
        assert history.records[0].quantity == 4.0
        note = project_manager.garden_journal_notes[note_id]
        assert note["date"] == "2026-06-25"
        assert "4 kg" in note["text"]

    def test_delete_removes_record_and_note_and_undo_restores(
        self, project_manager: ProjectManager
    ) -> None:
        rec = HarvestRecord(date="2026-06-24", quantity=2.5, unit="kg")
        AddHarvestRecordCommand(
            project_manager, "p1", rec, species_key="tomato", species_name="Tomato"
        ).execute()
        note_id = project_manager.get_harvest_history("p1").records[0].journal_note_id

        cmd = DeleteHarvestRecordCommand(project_manager, "p1", rec.id)
        cmd.execute()
        assert project_manager.get_harvest_history("p1").records == []
        assert note_id not in project_manager.garden_journal_notes
        cmd.undo()
        assert len(project_manager.get_harvest_history("p1").records) == 1
        assert note_id in project_manager.garden_journal_notes

    def test_delete_last_record_removes_key(
        self, project_manager: ProjectManager
    ) -> None:
        rec = HarvestRecord(date="2026-06-24", quantity=2.5, unit="kg")
        AddHarvestRecordCommand(
            project_manager, "p1", rec, species_key="tomato", species_name="Tomato"
        ).execute()
        DeleteHarvestRecordCommand(project_manager, "p1", rec.id).execute()
        # No phantom empty history left behind.
        assert "p1" not in project_manager.harvest_logs


# ---------------------------------------------------------------------------
# Persistence
# ---------------------------------------------------------------------------

class TestOgpRoundTrip:
    def test_harvest_logs_persist_through_save_load(
        self, project_manager: ProjectManager, scene: CanvasScene, tmp_path: Path
    ) -> None:
        plant = RectangleItem(100, 100, 50, 50, object_type=ObjectType.PERENNIAL)
        scene.addItem(plant)
        rec = HarvestRecord(date="2026-06-24", quantity=2.5, unit="kg")
        AddHarvestRecordCommand(
            project_manager, str(plant.item_id), rec,
            species_key="tomato", species_name="Tomato",
        ).execute()

        path = tmp_path / "test.ogp"
        project_manager.save(scene, path)
        with open(path, encoding="utf-8") as f:
            raw = json.load(f)
        assert "harvest_logs" in raw
        assert str(plant.item_id) in raw["harvest_logs"]

        scene2 = CanvasScene(width_cm=1000, height_cm=800)
        pm2 = ProjectManager()
        pm2.load(scene2, path)
        history = pm2.get_harvest_history(str(plant.item_id))
        assert len(history.records) == 1
        assert history.records[0].quantity == 2.5
        assert history.species_name == "Tomato"

    def test_backwards_compat_missing_key(self) -> None:
        from open_garden_planner.core.project import ProjectData

        restored = ProjectData.from_dict({"version": "1.4", "objects": []})
        assert restored.harvest_logs == {}

    def test_season_carryover_keeps_harvest(
        self, project_manager: ProjectManager, scene: CanvasScene, tmp_path: Path
    ) -> None:
        plant = RectangleItem(100, 100, 50, 50, object_type=ObjectType.PERENNIAL)
        scene.addItem(plant)
        AddHarvestRecordCommand(
            project_manager, str(plant.item_id),
            HarvestRecord(date="2026-06-24", quantity=2.5, unit="kg"),
            species_key="tomato", species_name="Tomato",
        ).execute()
        season_a = tmp_path / "2026.ogp"
        project_manager.save(scene, season_a)
        project_manager._season_year = 2026  # type: ignore[attr-defined]
        season_b = tmp_path / "2027.ogp"
        project_manager.create_new_season(scene, 2027, season_b, keep_plants=True)
        with open(season_b, encoding="utf-8") as f:
            raw = json.load(f)
        carried = raw.get("harvest_logs", {})
        assert str(plant.item_id) in carried
        # The new season starts with a blank journal, so the carried record's
        # journal link is severed (no dangling reference).
        assert raw.get("garden_journal_notes", {}) == {}
        rec_raw = carried[str(plant.item_id)]["records"][0]
        assert rec_raw.get("journal_note_id") is None


# ---------------------------------------------------------------------------
# Aggregation + CSV
# ---------------------------------------------------------------------------

class TestAggregationAndExport:
    def test_dashboard_totals_match(self, project_manager: ProjectManager) -> None:
        for q in (2.0, 1.5):
            AddHarvestRecordCommand(
                project_manager, "p1",
                HarvestRecord(date="2026-06-24", quantity=q, unit="kg"),
                species_key="tomato", species_name="Tomato",
            ).execute()
        rows = aggregate_by_species_year(project_manager.harvest_logs)
        assert len(rows) == 1
        assert rows[0].total_quantity == 3.5
        assert rows[0].entry_count == 2

    def test_csv_export_row_count(
        self, project_manager: ProjectManager, tmp_path: Path
    ) -> None:
        AddHarvestRecordCommand(
            project_manager, "p1",
            HarvestRecord(date="2026-06-24", quantity=2.0, unit="kg"),
            species_key="tomato", species_name="Tomato",
        ).execute()
        AddHarvestRecordCommand(
            project_manager, "p2",
            HarvestRecord(date="2025-07-01", quantity=5, unit="pcs"),
            species_key="lettuce", species_name="Lettuce",
        ).execute()
        path = tmp_path / "harvest.csv"
        n = ExportService.export_harvest_to_csv(project_manager.harvest_logs, path)
        assert n == 2
        text = path.read_text(encoding="utf-8-sig")
        assert "Tomato" in text
        assert "Lettuce" in text

    def test_csv_unnamed_target_shows_label_not_blank(
        self, project_manager: ProjectManager, tmp_path: Path
    ) -> None:
        # Consistency with the table + PDF: an unnamed, species-less target
        # exports the localized "Unnamed" label, not an empty species cell nor
        # the internal target:<uuid> key.
        from PyQt6.QtCore import QCoreApplication

        AddHarvestRecordCommand(
            project_manager, "bed-1",
            HarvestRecord(date="2026-06-24", quantity=2.0, unit="kg"),
            species_key="", species_name="",
        ).execute()
        path = tmp_path / "harvest.csv"
        ExportService.export_harvest_to_csv(project_manager.harvest_logs, path)
        text = path.read_text(encoding="utf-8-sig")
        assert "target:" not in text
        assert QCoreApplication.translate("HarvestView", "Unnamed") in text


# ---------------------------------------------------------------------------
# Dashboard view (end-to-end UI)
# ---------------------------------------------------------------------------

class TestHarvestView:
    def test_view_renders_rows_and_navigates(
        self, qtbot: object, project_manager: ProjectManager, scene: CanvasScene
    ) -> None:
        AddHarvestRecordCommand(
            project_manager, "p1",
            HarvestRecord(date="2026-06-24", quantity=2.5, unit="kg"),
            species_key="tomato", species_name="Tomato",
        ).execute()
        view = HarvestView(scene, project_manager)
        qtbot.addWidget(view)  # type: ignore[attr-defined]
        view.refresh()
        assert view._table.rowCount() == 1
        assert view._table.item(0, 0).text() == "Tomato"

        captured: list[str] = []
        view.navigate_to_species.connect(captured.append)
        view._on_row_double_clicked(view._table.item(0, 0))
        assert captured == ["tomato"]

    def test_export_csv_runs_the_agents_export_csv(
        self, qtbot: object, project_manager: ProjectManager, scene: CanvasScene,
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """#826 group B: the dashboard's Export CSV is ``export_csv(kind="harvest")``, run
        with the app's context; without one the write is dropped and logged."""
        from PyQt6.QtWidgets import QFileDialog

        from open_garden_planner.ui.operations.files import export_csv
        from tests.op_context import standalone_context

        AddHarvestRecordCommand(
            project_manager, "p1",
            HarvestRecord(date="2026-06-24", quantity=2.5, unit="kg"),
            species_key="tomato", species_name="Tomato",
        ).execute()
        view = HarvestView(scene, project_manager)
        qtbot.addWidget(view)  # type: ignore[attr-defined]
        by_button = tmp_path / "button.csv"
        monkeypatch.setattr(
            QFileDialog, "getSaveFileName", lambda *_a, **_k: (str(by_button), "")
        )
        view._export_btn.click()
        assert not by_button.exists(), "no context: nothing written"

        context = standalone_context(scene=scene, project_manager=project_manager)
        view.set_operation_context(context)
        view._export_btn.click()
        by_tool = tmp_path / "tool.csv"
        written = export_csv(context, kind="harvest", file_path=str(by_tool))
        assert by_button.read_bytes() == by_tool.read_bytes()
        assert written["row_count"] == 1
        assert view._status_label.text().endswith("button.csv")

    def test_view_empty_state(
        self, qtbot: object, project_manager: ProjectManager, scene: CanvasScene
    ) -> None:
        view = HarvestView(scene, project_manager)
        qtbot.addWidget(view)  # type: ignore[attr-defined]
        assert view._table.rowCount() == 0
        # The empty-state label is shown and the table hidden (checked via the
        # explicit setVisible state — isVisible() needs a shown top-level window).
        assert not view._empty_label.isHidden()
        assert view._table.isHidden()

    def test_unnamed_target_shows_label_not_internal_key(
        self, qtbot: object, project_manager: ProjectManager, scene: CanvasScene
    ) -> None:
        # A harvest logged on an unnamed, species-less target (empty species
        # name) must render a friendly label, never the internal "target:<uuid>"
        # grouping key (the bug seen on the dashboard for an unnamed bed).
        AddHarvestRecordCommand(
            project_manager, "bed-1",
            HarvestRecord(date="2026-06-24", quantity=2.0, unit="kg"),
            species_key="", species_name="",
        ).execute()
        view = HarvestView(scene, project_manager)
        qtbot.addWidget(view)  # type: ignore[attr-defined]
        view.refresh()
        assert view._table.rowCount() == 1
        shown = view._table.item(0, 0).text()
        assert not shown.startswith("target:")
        assert shown == view.tr("Unnamed")
        # An unkeyed target still navigates — by its target id, so the one item
        # (e.g. the bed) gets selected on the canvas.
        captured: list[str] = []
        view.navigate_to_species.connect(captured.append)
        view._on_row_double_clicked(view._table.item(0, 0))
        assert captured == ["target:bed-1"]


# ---------------------------------------------------------------------------
# Dialog (UI)
# ---------------------------------------------------------------------------

class TestHarvestLogDialog:
    def test_result_record_round_trips_values(self, qtbot: object) -> None:
        from open_garden_planner.ui.dialogs import HarvestLogDialog

        dlg = HarvestLogDialog(target_id="p1", target_name="Tomato")
        qtbot.addWidget(dlg)  # type: ignore[attr-defined]
        dlg.set_values(
            date="2026-06-24", quantity=3.0, unit="pcs", quality="good", notes="n"
        )
        assert dlg.has_new_entry is True
        rec = dlg.result_record()
        assert rec.date == "2026-06-24"
        assert rec.quantity == 3.0
        assert rec.unit == "pcs"
        assert rec.quality == "good"
        assert rec.notes == "n"

    def test_journal_dialog_preserves_harvest_tag(self, qtbot: object) -> None:
        # Editing a harvest-linked note through the Journal dialog must not
        # strip its ["harvest"] tag (US-C1 desync guard).
        from open_garden_planner.models.journal_note import JournalNote
        from open_garden_planner.ui.dialogs.journal_note_dialog import (
            JournalNoteDialog,
        )

        note = JournalNote(date="2026-06-24", text="Harvested 2 kg", tags=["harvest"])
        dlg = JournalNoteDialog(note=note)
        qtbot.addWidget(dlg)  # type: ignore[attr-defined]
        assert dlg.result_note().tags == ["harvest"]


# ---------------------------------------------------------------------------
# Dashboard → canvas navigation (full app)
# ---------------------------------------------------------------------------

class TestHarvestNavigation:
    """Double-clicking a species row selects the matching plant on the canvas.

    The dashboard emits a canonical ``species_key`` (ADR-016: lowercased
    source_id→scientific→common). ``_on_highlight_species`` previously compared
    that key against the plant's raw-cased display name and never matched, so
    nothing got selected (manual-test #7). It now matches on the canonical key.
    """

    def test_double_click_row_selects_species_on_canvas(
        self, qtbot: object
    ) -> None:
        from open_garden_planner.app.application import GardenPlannerApp
        from open_garden_planner.models.plant_data import species_key
        from open_garden_planner.ui.canvas.items import CircleItem

        win = GardenPlannerApp()
        qtbot.addWidget(win)  # type: ignore[attr-defined]

        sp = {"common_name": "Goose Plum", "scientific_name": "Prunus americana"}
        plum = CircleItem(
            center_x=200, center_y=200, radius=20,
            object_type=ObjectType.TREE, name="Goose Plum",
        )
        plum.metadata["plant_species"] = dict(sp)
        win.canvas_scene.addItem(plum)

        other = CircleItem(
            center_x=900, center_y=900, radius=20,
            object_type=ObjectType.TREE, name="Birch",
        )
        win.canvas_scene.addItem(other)

        # Emit exactly what the Harvest dashboard double-click emits.
        win._on_highlight_species(species_key(sp))

        assert plum.isSelected()
        assert not other.isSelected()

    def test_double_click_bed_row_selects_bed_on_canvas(
        self, qtbot: object
    ) -> None:
        # A bed (or any species-less target) row carries a ``target:<uuid>`` key
        # and must select that one item by id — previously it navigated nowhere.
        from open_garden_planner.app.application import GardenPlannerApp
        from open_garden_planner.core.object_types import ObjectType as _OT
        from open_garden_planner.ui.canvas.items.rectangle_item import RectangleItem

        win = GardenPlannerApp()
        qtbot.addWidget(win)  # type: ignore[attr-defined]

        bed = RectangleItem(100, 100, 200, 150, object_type=_OT.RAISED_BED)
        win.canvas_scene.addItem(bed)
        other = RectangleItem(600, 600, 100, 100, object_type=_OT.RAISED_BED)
        win.canvas_scene.addItem(other)

        win._on_highlight_species(f"target:{bed.item_id}")

        # Selection is deferred via QTimer in _select_items_by_id.
        qtbot.waitUntil(lambda: bed.isSelected())  # type: ignore[attr-defined]
        assert not other.isSelected()

    def test_harvest_species_for_unnamed_bed_uses_type_name(
        self, qtbot: object
    ) -> None:
        # Logging a harvest on a live unnamed bed must cache the bed's localized
        # object-type name (e.g. "Raised Bed"), never an empty name (which would
        # surface as the internal target:<uuid> key on the dashboard).
        from open_garden_planner.app.application import GardenPlannerApp
        from open_garden_planner.core.object_types import ObjectType as _OT
        from open_garden_planner.core.object_types import (
            get_translated_display_name,
        )
        from open_garden_planner.ui.canvas.items.rectangle_item import RectangleItem

        win = GardenPlannerApp()
        qtbot.addWidget(win)  # type: ignore[attr-defined]

        bed = RectangleItem(100, 100, 200, 150, object_type=_OT.RAISED_BED)
        bed.name = ""
        win.canvas_scene.addItem(bed)

        from open_garden_planner.ui.operations.records import harvest_species_for_target

        key, name = harvest_species_for_target(win._agent_host.op_context, str(bed.item_id), "")
        assert key == ""
        assert name == get_translated_display_name(_OT.RAISED_BED)
