"""Unit tests for the one-time library migration to Documents (#767)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from open_garden_planner.models import atomic_io, storage_paths
from open_garden_planner.services.library_migration import (
    LIBRARY_ITEMS,
    MIGRATION_MARKER,
    README_FILENAME,
    ensure_library_ready,
)


@pytest.fixture(autouse=True)
def _documents_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    docs = tmp_path / "Docs"
    monkeypatch.setattr(storage_paths, "get_documents_dir", lambda: docs)
    storage_paths.set_library_fallback(None)
    yield
    storage_paths.set_library_fallback(None)


def _library() -> Path:
    return storage_paths.library_dir_path()


def _legacy_tree(legacy: Path) -> None:
    legacy.mkdir(parents=True, exist_ok=True)
    (legacy / "custom_plants.json").write_text(
        json.dumps({"version": "1.0", "plants": {"p1": {"common_name": "Thyme"}}}),
        encoding="utf-8",
    )
    (legacy / "seed_inventory.json").write_text(
        json.dumps([{"id": "s1", "species_name": "Tomato"}]), encoding="utf-8"
    )
    (legacy / "custom_companion_rules.json").write_text(
        json.dumps({"rules": [{"plant_a": "apple", "plant_b": "chive", "type": "beneficial"}]}),
        encoding="utf-8",
    )
    (legacy / "plant_lists.json").write_text(
        json.dumps({"version": "1.0", "lists": []}), encoding="utf-8"
    )
    (legacy / "guilds").mkdir()
    (legacy / "guilds" / "g1.json").write_text('{"id": "g1"}', encoding="utf-8")
    (legacy / "templates").mkdir()
    (legacy / "templates" / "my plan.ogp").write_text('{"objects": []}', encoding="utf-8")


def test_migration_copies_every_item_leaves_backup_and_writes_readme_and_marker(
    tmp_path: Path,
) -> None:
    legacy = tmp_path / "appdata"
    library = _library()
    _legacy_tree(legacy)

    outcome = ensure_library_ready(library_dir=library, legacy_dir=legacy)

    assert outcome.status == "migrated"
    assert set(outcome.copied) == {name for name, _folder in LIBRARY_ITEMS}
    assert outcome.error == ""
    assert storage_paths.get_library_dir() == library
    assert (library / "custom_plants.json").read_bytes() == (legacy / "custom_plants.json").read_bytes()
    assert (library / "seed_inventory.json").read_bytes() == (legacy / "seed_inventory.json").read_bytes()
    assert (library / "guilds" / "g1.json").is_file()
    assert (library / "templates" / "my plan.ogp").is_file()
    assert (library / README_FILENAME).is_file()
    readme = (library / README_FILENAME).read_text(encoding="utf-8")
    assert "plants" in readme and "seed packets" in readme and "templates" in readme
    assert "Deleting this folder deletes" in readme
    assert (library / MIGRATION_MARKER).is_file()
    # The old folder is left in place as a backup, never moved.
    for name, _folder in LIBRARY_ITEMS:
        assert (legacy / name).exists()
    assert legacy.is_dir()


@pytest.mark.guard
def test_second_run_is_idempotent_and_changes_nothing(tmp_path: Path) -> None:
    legacy = tmp_path / "appdata"
    library = _library()
    _legacy_tree(legacy)
    first = ensure_library_ready(library_dir=library, legacy_dir=legacy)
    assert first.status == "migrated"
    before = {
        path.relative_to(library).as_posix(): path.read_bytes()
        for path in library.rglob("*") if path.is_file()
    }
    # A new legacy file and a deleted target must not change anything after the marker.
    (legacy / "seed_inventory.json").write_text("[]", encoding="utf-8")
    (legacy / "plant_lists.json").unlink()

    second = ensure_library_ready(library_dir=library, legacy_dir=legacy)

    assert second.status == "already_migrated"
    assert second.copied == ()
    after = {
        path.relative_to(library).as_posix(): path.read_bytes()
        for path in library.rglob("*") if path.is_file()
    }
    assert after == before


def test_existing_targets_are_never_overwritten(tmp_path: Path) -> None:
    legacy = tmp_path / "appdata"
    library = _library()
    _legacy_tree(legacy)
    library.mkdir(parents=True)
    newer = {"version": "1.0", "plants": {"p1": {"common_name": "Newer Thyme"}}}
    (library / "custom_plants.json").write_text(json.dumps(newer), encoding="utf-8")
    (library / "guilds").mkdir()
    (library / "guilds" / "own.json").write_text('{"id": "own"}', encoding="utf-8")

    outcome = ensure_library_ready(library_dir=library, legacy_dir=legacy)

    assert outcome.status == "migrated"
    assert json.loads((library / "custom_plants.json").read_text(encoding="utf-8")) == newer
    assert sorted(p.name for p in (library / "guilds").iterdir()) == ["own.json"]
    assert "custom_plants.json" in outcome.kept_existing
    assert "guilds" in outcome.kept_existing
    # A missing target is still copied.
    assert (library / "seed_inventory.json").is_file()


def test_partial_old_folder_copies_only_what_exists(tmp_path: Path) -> None:
    legacy = tmp_path / "appdata"
    legacy.mkdir()
    (legacy / "seed_inventory.json").write_text(
        json.dumps([{"id": "s1", "species_name": "Carrot"}]), encoding="utf-8"
    )
    (legacy / "templates").mkdir()
    (legacy / "templates" / "t.ogp").write_text("{}", encoding="utf-8")
    library = _library()

    outcome = ensure_library_ready(library_dir=library, legacy_dir=legacy)

    assert outcome.status == "migrated"
    assert set(outcome.copied) == {"seed_inventory.json", "templates"}
    assert "custom_plants.json" in outcome.missing
    assert (library / "seed_inventory.json").is_file()
    assert (library / "templates" / "t.ogp").is_file()
    assert not (library / "custom_plants.json").exists()
    assert (library / MIGRATION_MARKER).is_file()


def test_no_old_folder_at_all_still_prepares_library(tmp_path: Path) -> None:
    legacy = tmp_path / "missing-appdata"
    library = _library()

    outcome = ensure_library_ready(library_dir=library, legacy_dir=legacy)

    assert outcome.status == "migrated"
    assert outcome.legacy_present is False
    assert outcome.copied == ()
    assert set(outcome.missing) == {name for name, _folder in LIBRARY_ITEMS}
    assert (library / README_FILENAME).is_file()
    assert (library / MIGRATION_MARKER).is_file()
    assert not legacy.exists()


def test_failed_migration_falls_back_to_legacy_and_retries(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    legacy = tmp_path / "appdata"
    library = _library()
    _legacy_tree(legacy)
    real_write = atomic_io.atomic_write_text
    calls = {"count": 0}

    def failing_write(path: Path, text: str, **kwargs: object) -> None:
        calls["count"] += 1
        raise PermissionError("Controlled Folder Access")

    monkeypatch.setattr(atomic_io, "atomic_write_text", failing_write)
    monkeypatch.setattr(storage_paths, "legacy_library_dir", lambda: legacy)
    library = _library()
    failed = ensure_library_ready()

    assert failed.status == "failed"
    assert "Controlled Folder Access" in failed.error
    assert failed.copied, "the copies before the failing write landed"
    assert not (library / MIGRATION_MARKER).exists()
    assert storage_paths.get_library_dir() == legacy
    # A failed attempt removes only what it created, so the next start retries cleanly.
    assert not (library / "custom_plants.json").exists()
    assert not (library / "guilds").exists()
    assert not (library / README_FILENAME).exists()
    # The old folder's data is intact and in use; session edits land there.
    assert (legacy / "custom_plants.json").is_file()
    edited = json.loads((legacy / "custom_plants.json").read_text(encoding="utf-8"))
    edited["plants"]["p1"]["common_name"] = "Thyme edited in fallback"
    (legacy / "custom_plants.json").write_text(json.dumps(edited), encoding="utf-8")

    # Retry copies the live legacy content; no stale partial target hides it.
    monkeypatch.setattr(atomic_io, "atomic_write_text", real_write)
    retried = ensure_library_ready()

    assert retried.status == "migrated"
    assert "custom_plants.json" in retried.copied
    copied_file = library / "custom_plants.json"
    assert "Thyme edited in fallback" in copied_file.read_text(encoding="utf-8")
    assert (library / "seed_inventory.json").is_file()
    assert (library / MIGRATION_MARKER).is_file()
    assert storage_paths.get_library_dir() == library


def test_explicit_migration_paths_do_not_touch_the_session_fallback(
    tmp_path: Path,
) -> None:
    legacy = tmp_path / "appdata"
    legacy.mkdir()
    blocked = tmp_path / "blocked"
    blocked.write_text("not a folder", encoding="utf-8")
    before = storage_paths.get_library_dir()
    failed = ensure_library_ready(library_dir=blocked, legacy_dir=legacy)
    assert failed.status == "failed"
    assert storage_paths.get_library_dir() == before


def test_unwritable_library_root_falls_back_then_retries(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    legacy = tmp_path / "appdata"
    legacy.mkdir()
    (legacy / "custom_plants.json").write_text('{"plants": {}}', encoding="utf-8")
    blocked = _library()
    blocked.parent.mkdir(parents=True)
    blocked.write_text("not a folder", encoding="utf-8")
    monkeypatch.setattr(storage_paths, "library_dir_path", lambda: blocked)
    monkeypatch.setattr(storage_paths, "legacy_library_dir", lambda: legacy)

    failed = ensure_library_ready()
    assert failed.status == "failed"
    assert storage_paths.get_library_dir() == legacy

    blocked.unlink()
    retried = ensure_library_ready()
    assert retried.status == "migrated"
    assert (blocked / "custom_plants.json").is_file()
    assert storage_paths.get_library_dir() == blocked


def test_library_path_is_documents_open_garden_planner_library(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(storage_paths, "get_documents_dir", lambda: tmp_path / "Docs")
    storage_paths.set_library_fallback(None)
    assert storage_paths.library_dir_path() == tmp_path / "Docs" / "Open Garden Planner" / "Library"
    assert storage_paths.get_library_dir() == storage_paths.library_dir_path()
    storage_paths.set_library_fallback(tmp_path / "legacy")
    assert storage_paths.get_library_dir() == tmp_path / "legacy"
    storage_paths.set_library_fallback(None)
    assert storage_paths.get_library_dir() == storage_paths.library_dir_path()


def test_xdg_documents_dir_is_read_without_qt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = tmp_path / "config"
    config.mkdir()
    (config / "user-dirs.dirs").write_text(
        '# comment\nXDG_DESKTOP_DIR="$HOME/Desktop"\nXDG_DOCUMENTS_DIR="$HOME/OneDrive/Documents"\n',
        encoding="utf-8",
    )
    monkeypatch.setenv("XDG_CONFIG_HOME", str(config))
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
    assert storage_paths._xdg_documents_dir() == tmp_path / "home" / "OneDrive" / "Documents"
