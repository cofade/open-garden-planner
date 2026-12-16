"""Integration tests: File > Export library / Import library and the startup notice (#767)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from PyQt6.QtWidgets import QFileDialog, QMessageBox

from open_garden_planner.app.application import GardenPlannerApp
from open_garden_planner.app.settings import get_settings
from open_garden_planner.services.library_migration import MigrationOutcome
from open_garden_planner.ui.operations import libraries as library_operations
from tests.library_helpers import Libraries, isolate_app_libraries


@pytest.fixture()
def app_and_libraries(
    qtbot: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[GardenPlannerApp, Libraries]:
    libs = isolate_app_libraries(tmp_path / "library", monkeypatch)
    get_settings().show_welcome_on_startup = False
    monkeypatch.setattr(
        QMessageBox, "question", lambda *_a, **_k: QMessageBox.StandardButton.Discard
    )
    app = GardenPlannerApp()
    qtbot.addWidget(app)
    try:
        yield app, libs
    finally:
        app._stop_agent_api()


def _wipe_visible_library(libs: Libraries) -> None:
    for packet in list(libs.seeds.all()):
        libs.seeds.remove(packet.id)
    libs.seeds.save()
    for plant_id, _plant in list(libs.plants.get_all_plants()):
        libs.plants.remove_plant(plant_id)
    for path in list(libs.root.rglob("*")):
        if path.is_file():
            path.unlink()


@pytest.mark.guard
def test_add_custom_plant_and_seed_packet_export_wipe_import_and_import_again(
    app_and_libraries: tuple[GardenPlannerApp, Libraries],
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app, libs = app_and_libraries
    ctx = app._agent_host.op_context
    library_operations.save_custom_plant(
        ctx,
        fields={
            "scientific_name": "Thymus vulgaris",
            "common_name": "Garden thyme",
            "max_height_cm": 35.0,
        },
    )
    library_operations.save_seed_packet(
        ctx, fields={"species_name": "Tomato", "variety": "Moneymaker", "quantity": 30.0}
    )
    archive_path = tmp_path / "my library.ogplib"

    errors: list[tuple[str, str]] = []
    summary: list[str] = []
    monkeypatch.setattr(
        QMessageBox, "critical", lambda _parent, title, text, *_a, **_k: errors.append((title, text))
    )
    monkeypatch.setattr(
        QMessageBox, "information",
        lambda _parent, _title, text, *_a, **_k: summary.append(text),
    )
    monkeypatch.setattr(
        QFileDialog, "getSaveFileName", lambda *_a, **_k: (str(archive_path), "")
    )
    monkeypatch.setattr(
        QFileDialog, "getOpenFileName", lambda *_a, **_k: (str(archive_path), "")
    )

    app._on_export_library()
    assert errors == []
    assert archive_path.is_file()
    first_export = archive_path.read_bytes()
    app._on_export_library()
    assert errors == []
    assert archive_path.read_bytes() == first_export

    _wipe_visible_library(libs)
    assert libs.plants.get_all_plants() == []
    assert libs.seeds.all() == []

    app._on_import_library()
    assert errors == []
    assert len(summary) == 1
    assert "Custom plants: 1 added, 0 skipped" in summary[0]
    assert "Seed inventory: 1 added, 0 skipped" in summary[0]
    assert [plant.common_name for _, plant in libs.plants.get_all_plants()] == ["Garden thyme"]
    assert [(packet.species_name, packet.variety, packet.quantity) for packet in libs.seeds.all()] == [
        ("Tomato", "Moneymaker", 30.0)
    ]
    # The Seed Inventory tab refreshed from the operation.
    assert app.seed_inventory_view._store.all() == libs.seeds.all()

    before = {
        path.relative_to(libs.root).as_posix(): path.read_bytes()
        for path in libs.root.rglob("*") if path.is_file()
    }
    summary.clear()
    app._on_import_library()
    assert errors == []
    assert len(summary) == 1
    assert "Custom plants: 0 added, 1 skipped" in summary[0]
    assert "Seed inventory: 0 added, 1 skipped" in summary[0]
    after = {
        path.relative_to(libs.root).as_posix(): path.read_bytes()
        for path in libs.root.rglob("*") if path.is_file()
    }
    assert after == before
    assert [plant.common_name for _, plant in libs.plants.get_all_plants()] == ["Garden thyme"]
    assert [packet.species_name for packet in libs.seeds.all()] == ["Tomato"]


def test_import_invalid_library_reports_error_and_changes_nothing(
    app_and_libraries: tuple[GardenPlannerApp, Libraries],
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app, libs = app_and_libraries
    bad = tmp_path / "broken.ogplib"
    bad.write_text("not a zip", encoding="utf-8")
    errors: list[tuple[str, str]] = []
    monkeypatch.setattr(
        QMessageBox, "critical", lambda _parent, title, text, *_a, **_k: errors.append((title, text))
    )
    monkeypatch.setattr(
        QFileDialog, "getOpenFileName", lambda *_a, **_k: (str(bad), "")
    )
    before = libs.state()
    app._on_import_library()
    assert len(errors) == 1
    assert "not an Open Garden Planner library" in errors[0][1]
    assert libs.state() == before


def test_export_write_failure_reports_the_plan_save_error_path(
    app_and_libraries: tuple[GardenPlannerApp, Libraries],
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from open_garden_planner.services import library_transfer

    app, _libs = app_and_libraries
    target = tmp_path / "out.ogplib"

    def fail(*_args: Any, **_kwargs: Any) -> dict[str, int]:
        raise PermissionError("Controlled Folder Access")

    monkeypatch.setattr(library_transfer, "write_library_archive", fail)
    errors: list[tuple[str, str]] = []
    monkeypatch.setattr(
        QMessageBox, "critical", lambda _parent, title, text, *_a, **_k: errors.append((title, text))
    )
    monkeypatch.setattr(
        QFileDialog, "getSaveFileName", lambda *_a, **_k: (str(target), "")
    )
    app._on_export_library()
    assert len(errors) == 1
    assert "Failed to save file:" in errors[0][1]
    assert "Controlled Folder Access" in errors[0][1]
    assert not target.exists()


def test_startup_failure_shows_one_non_modal_message_and_uses_legacy_folder(
    qtbot: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import open_garden_planner.services.library_migration as migration_module
    from open_garden_planner.models import storage_paths

    legacy = tmp_path / "old-library"
    legacy.mkdir()
    get_settings().show_welcome_on_startup = False
    monkeypatch.setattr(
        QMessageBox, "question", lambda *_a, **_k: QMessageBox.StandardButton.Discard
    )
    calls = {"count": 0}

    def failed_migration() -> MigrationOutcome:
        calls["count"] += 1
        storage_paths.set_library_fallback(legacy)
        return MigrationOutcome(
            "failed", tmp_path / "Library", legacy, error="Controlled Folder Access"
        )

    # application.py imports the function lazily from services.library_migration.
    monkeypatch.setattr(migration_module, "ensure_library_ready", failed_migration)
    app = GardenPlannerApp()
    qtbot.addWidget(app)
    try:
        assert calls["count"] == 1
        assert app._library_migration_outcome.status == "failed"
        # The session library folder is the legacy one, so no store looks empty.
        assert storage_paths.get_library_dir() == legacy
        qtbot.waitUntil(lambda: app._library_migration_notice is not None, timeout=2000)
        notice = app._library_migration_notice
        assert notice is not None and not notice.isModal()
        assert "could not move your library to Documents" in notice.text()
        assert "Controlled Folder Access" in notice.text()
        notice.close()
    finally:
        app._stop_agent_api()
        storage_paths.set_library_fallback(None)
